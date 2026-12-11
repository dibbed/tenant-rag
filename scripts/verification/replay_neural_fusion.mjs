/** Optional dependency-free research replay (Node.js 18+); not a TenantRAG runtime dependency. */
import { readFileSync, writeFileSync } from "node:fs";
import { createHash } from "node:crypto";
function analyze(payload, queries, docs) {
  const assert=(ok,msg)=>{if(!ok)throw new Error(msg)};
  const mean=v=>v.reduce((a,b)=>a+b,0)/v.length;
  const strategies=["bm25","dense_e5","rrf_e5","linear_e5_0.9"];
  assert(payload.model==="intfloat/multilingual-e5-small" && payload.revision==="614241f622f53c4eeff9890bdc4f31cfecc418b3" && payload.split==="dev" && payload.fallback===false,"unexpected source");
  assert(new Set(queries.map(q=>q.id)).size===queries.length && new Set(docs.map(d=>d.passage_id)).size===docs.length,"duplicate input IDs");
  const documentMap=new Map(docs.map(d=>[d.passage_id,d]));
  const queryMap=new Map(queries.map(q=>[q.id,q]));
  const rows=new Map();
  for(const row of payload.rows){
    assert(queryMap.has(row.id)&&strategies.includes(row.strategy),"unknown source row");
    if(!rows.has(row.id))rows.set(row.id,{});
    assert(!rows.get(row.id)[row.strategy],"duplicate source row");
    rows.get(row.id)[row.strategy]=row;
  }
  function metrics(list,gold) {
    const g=new Set(gold),rel=list.map(x=>+g.has(x));
    const dcg=k=>rel.slice(0,k).reduce((s,x,i)=>s+x/Math.log2(i+2),0);
    const ideal=k=>Array.from({length:Math.min(k,g.size)},(_,i)=>1/Math.log2(i+2)).reduce((a,b)=>a+b,0);
    return {recall_at_5:rel.slice(0,5).reduce((a,b)=>a+b,0)/g.size,recall_at_10:rel.slice(0,10).reduce((a,b)=>a+b,0)/g.size,mrr_at_10:rel.indexOf(1)<0?0:1/(1+rel.indexOf(1)),ndcg_at_5:dcg(5)/ideal(5),ndcg_at_10:dcg(10)/ideal(10)};
  }
  function fuse(left,right,method,w,k=60) {
    const out=new Map();
    for(const [list,weight] of [[left,w],[right,1-w]]){
      if(weight===0||!list.length)continue;
      const lo=Math.min(...list.map(x=>x.score)),hi=Math.max(...list.map(x=>x.score)),scale=Math.max(Math.abs(lo),Math.abs(hi));
      for(let i=0;i<list.length;i++){
        const x=list[i],v=method==="wrrf"?1/(k+i+1):method==="rank"?1/(i+1):lo===hi?1:(x.score/scale-lo/scale)/(hi/scale-lo/scale);
        out.set(x.id,(out.get(x.id)||0)+weight*v);
      }
    }
    return [...out].sort((a,b)=>b[1]-a[1]||(a[0]<b[0]?-1:a[0]>b[0]?1:0)).map(x=>x[0]);
  }
  const eq=(x,y)=>JSON.stringify(x)===JSON.stringify(y);
  assert(eq(fuse([{id:"a",score:1}],[{id:"b",score:1}],"wrrf",1),["a"]),"zero-weight source");
  assert(eq(fuse([{id:"b",score:1}],[{id:"a",score:1}],"wrrf",0.5),["a","b"]),"deterministic ties");
  assert(eq(fuse([{id:"a",score:1}],[{id:"a",score:1}],"minmax",0.5),["a"]),"unique fusion");
  let metricChecks=0,scopeChecks=0,rrfRankChecks=0,linearRankChecks=0;
  const eligible=queries.filter(q=>q.gold_passage_ids.length);
  for(const q of queries) {
    const g=rows.get(q.id);
    assert(q.split==="dev" && q.should_abstain===!q.gold_passage_ids.length,"unexpected answerability");
    assert(new Set(q.gold_passage_ids).size===q.gold_passage_ids.length,"duplicate gold");
    for(const pid of q.gold_passage_ids)assert(documentMap.get(pid)?.tenant_id===q.tenant_id,"foreign gold passage");
    assert(g&&Object.keys(g).length===4,"missing strategy");
    for(const s of strategies){
      const r=g[s],ids=r.final.map(x=>x.id);
      assert(r.tenant_id===q.tenant_id&&r.language===q.language&&r.category===q.category&&ids.length<=10&&new Set(ids).size===ids.length&&r.final.every((x,i)=>x.rank===i+1&&Number.isFinite(x.score)),"bad source row");
      assert(eq(Object.keys(r.ranks).sort(),[...q.gold_passage_ids].sort()),"gold rank keys");
      for(const id of ids){scopeChecks++;assert(documentMap.get(id)?.tenant_id===q.tenant_id,"foreign candidate")}
      if(!q.gold_passage_ids.length){assert(r.metrics===null,"unanswerable metrics");continue;}
      const m=metrics(ids,q.gold_passage_ids);
      for(const k of Object.keys(m)){metricChecks++;assert(Number.isFinite(r.metrics[k])&&Math.abs(m[k]-r.metrics[k])<=1e-10,"metric mismatch "+q.id+" "+s+" "+k)}
    }
    assert(eq(fuse(g.bm25.final,g.dense_e5.final,"wrrf",.5).slice(0,10),g.rrf_e5.final.map(x=>x.id)),"RRF ranking mismatch "+q.id);rrfRankChecks++;
    assert(eq(fuse(g.bm25.final,g.dense_e5.final,"minmax",.9).slice(0,10),g["linear_e5_0.9"].final.map(x=>x.id)),"linear ranking mismatch "+q.id);linearRankChecks++;
  }
  const configurations=[], rankingByConfig=new Map();
  for(const window of [5,10])for(const method of ["wrrf","rank","minmax"])for(const k of method==="wrrf"?[10,30,60,100]:[null])for(let i=0;i<=10;i++){
    const w=i/10,key=`${window}:${method}:${k??"na"}:${w.toFixed(1)}`;
    const per=eligible.map(q=>{
      const g=rows.get(q.id),l=g.bm25.final.slice(0,window),d=g.dense_e5.final.slice(0,window);
      const ranked=fuse(l,d,method,w,k??60),m=metrics(ranked.slice(0,10),q.gold_passage_ids),base=g.bm25.metrics.ndcg_at_5;
      const union=new Set([...l,...d].map(x=>x.id)),active=new Set([...(w>0?l:[]),...(w<1?d:[])].map(x=>x.id));
      return {id:q.id,lang:q.language,category:q.category,...m,delta:m.ndcg_at_5-base,sparse:l.length,dense:d.length,union:union.size,active:active.size,overlap:l.length+d.length-union.size,activeRecall:q.gold_passage_ids.filter(id=>active.has(id)).length/q.gold_passage_ids.length,final:ranked.slice(0,10)};
    });
    rankingByConfig.set(key,per);
    configurations.push({key,window,method,rank_constant:k,sparse_weight:w,ndcg_at_5:mean(per.map(x=>x.ndcg_at_5)),recall_at_5:mean(per.map(x=>x.recall_at_5)),mrr_at_10:mean(per.map(x=>x.mrr_at_10)),en:mean(per.filter(x=>x.lang==="en").map(x=>x.ndcg_at_5)),fa:mean(per.filter(x=>x.lang==="fa").map(x=>x.ndcg_at_5)),wins:per.filter(x=>x.delta>1e-8).length,ties:per.filter(x=>Math.abs(x.delta)<=1e-8).length,losses:per.filter(x=>x.delta< -1e-8).length,severe:per.filter(x=>x.delta<=-.25).length,mean_sparse:mean(per.map(x=>x.sparse)),mean_dense:mean(per.map(x=>x.dense)),mean_union:mean(per.map(x=>x.union)),mean_active:mean(per.map(x=>x.active)),mean_overlap:mean(per.map(x=>x.overlap)),candidate_recall:mean(per.map(x=>x.activeRecall)),ndcg_deltas:per.map(x=>x.delta)});
  }
  configurations.sort((a,b)=>b.ndcg_at_5-a.ndcg_at_5||a.severe-b.severe||a.losses-b.losses||(a.key<b.key?-1:a.key>b.key?1:0));
  const diagnostics=[];
  for(const q of eligible){const g=rows.get(q.id);for(const name of strategies.slice(1)){const delta=g[name].metrics.ndcg_at_5-g.bm25.metrics.ndcg_at_5;if(Math.abs(delta)>1e-8){
    const gold=q.gold_passage_ids.map(id=>({id,bm25:g.bm25.ranks[id],dense:g.dense_e5.ranks[id],final:g[name].ranks[id]}));
    diagnostics.push({id:q.id,language:q.language,category:q.category,strategy:name,delta,gold});
  }}}
  const best=configurations[0],bestRows=rankingByConfig.get(best.key);
  const oldRrf=bestRows.map(r=>r.ndcg_at_5-rows.get(r.id).rrf_e5.metrics.ndcg_at_5);
  return {split:"dev",queries:queries.length,answerable:eligible.length,query_ids:eligible.map(q=>q.id),audit:{metric_checks:metricChecks,candidate_scope_checks:scopeChecks,rrf_rank_checks:rrfRankChecks,linear_rank_checks:linearRankChecks,mismatches:0},grid:{methods:["wrrf","rank","minmax"],windows:[5,10],rank_constants:[10,30,60,100],sparse_weights:Array.from({length:11},(_,i)=>i/10),config_count:configurations.length,answerable_config_query_count:configurations.length*eligible.length},configurations,best_key:best.key,best_vs_standard_rrf:{delta:mean(oldRrf),wins:oldRrf.filter(x=>x>1e-8).length,ties:oldRrf.filter(x=>Math.abs(x)<=1e-8).length,losses:oldRrf.filter(x=>x< -1e-8).length},best_per_query:bestRows.map(r=>({id:r.id,ndcg_at_5:r.ndcg_at_5,delta:r.delta,final:r.final})),diagnostics};
}
const provenance = {
  "source_commit": "cc74439eca9486388d5ef284a32f30e0b3b17389",
  "source_paths": [
    "docs/research/retrieval-optimization/artifacts/neural-dense-dev.json",
    "evals/bilingual_corpus_v1/dev_queries.jsonl",
    "evals/bilingual_corpus_v1/corpus_docs.jsonl"
  ],
  "source_git_blobs": [
    "39797ff52fbdc858c213c8d3f6983b3e089815e5",
    "2e333d75c75a191c4f11d222972fcb6b848501ef",
    "3010e024424b87abec3eae47cbd80915ea847ae4"
  ],
  "warning": "Development-only replay from stored top-10 candidates. No retriever or model inference, held-out results, new latency measurements, or confirmatory statistical claims. Windows 5 and 10 are prefixes of original single probes (requested 20), not independent retrieval timings. Zero-weight branches are ignored for scoring, but both inputs were validated for scope."
};
function readPinned(path, expected) {
  const raw = Buffer.from(readFileSync(path,"utf8").replace(/\r\n/g,"\n"),"utf8");
  const blob = createHash("sha1").update("blob "+raw.length+"\0").update(raw).digest("hex");
  if(blob!==expected)throw new Error("Source Git blob mismatch: "+path);
  return raw.toString("utf8");
}
const inputs=provenance.source_paths.map((path,i)=>readPinned(path,provenance.source_git_blobs[i]));
const result=analyze(JSON.parse(inputs[0]),inputs[1].trim().split("\n").map(JSON.parse),inputs[2].trim().split("\n").map(JSON.parse));
const target="docs/research/retrieval-optimization/artifacts/neural-fusion-replay-dev.json";
writeFileSync(target,JSON.stringify({...provenance,...result},null,2)+"\n",{flag:"wx"});
console.log(JSON.stringify({audit:result.audit,grid:result.grid,best_key:result.best_key,best_vs_standard_rrf:result.best_vs_standard_rrf},null,2));
