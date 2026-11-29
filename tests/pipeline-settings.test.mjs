import assert from "node:assert/strict";
import test from "node:test";
import { buildNodes, coreFields, nodeEvidence, pipelineNodes, summaryText, traceNodes } from "../frontend/lib/pipeline-settings.js";

const step=(op,params={})=>({op,params});

test("map nodes follow the two-stage search and link repeated operations to the recorded row",()=>{
  const stage=name=>({name,retrievers:[step("dense",{index:name,top_k:0}),step("bm25")],fuse:step("rrf",{k:60}),top_k:5});
  const config={retrieval:[stage("coarse"),stage("fine")],post:[step("mmr"),step("mmr")],prompt:step("custom")};
  const nodes=buildNodes(config);
  assert.deepEqual(nodes.map(n=>n.slot),["retrieve","retrieve","fuse","retrieval","retrieve","retrieve","fuse","retrieval","post","post","prompt"]);
  assert.equal(nodes[0].group,nodes[1].group);
  assert.notEqual(nodes[0].group,nodes[4].group);
  assert.equal(summaryText(coreFields(nodes[0])[0],nodes[0]),"후보 0");
  const links=[0,1].map(row=>({operator:"post.mmr",path:"stages/mmr.jsonl",row,trace_key:row?"mmr#2":"mmr"}));
  const evidence=nodeEvidence(nodes[9],links,[{key:"mmr",retained:4},{key:"mmr#2",retained:2}]);
  assert.equal(evidence.link.row,1);
  assert.equal(evidence.stage.retained,2);
});

test("canonical list changes identify additions, removals and reordered instances",()=>{
  const a={post:[step("mmr"),step("limit"),step("mmr")]};
  const b={post:[step("mmr"),step("mmr"),step("min_score")]};
  const nodes=pipelineNodes(b,a,{post:[["mmr","limit","mmr"],["mmr","mmr","min_score"]]});
  assert.deepEqual(nodes.map(n=>n.status),[undefined,"변경","추가","삭제"]);
  assert.deepEqual(nodes[1].orderChange,[3,2]);
  assert.equal(nodes[3].before.position,1);
  assert.deepEqual(new Set(nodes.flatMap(n=>n.changes || [])),new Set(["post"]));
});

test("scoped and full panels retain nested, empty, false and unregistered settings",()=>{
  const params={content_ref:{sha256:"abc",chars:0},extra:[],empty:"",maybe:null,enabled:false};
  const parse=step("manual",params), node=buildNodes({parse})[0];
  assert.deepEqual(node.fields.map(f=>f.value),["abc",0,[],"",null,false]);
  assert.deepEqual(traceNodes({config:parse,stage:"pdf_parsing"})[0].fields.map(f=>f.value),node.fields.map(f=>f.value));
  const changed=pipelineNodes({parse:step("manual",{...params,enabled:true})},{parse},{"parse.params.enabled":[false,true]});
  assert.deepEqual(changed[0].changes,["parse.params.enabled"]);
  assert.deepEqual(traceNodes({config:{steps:[step("custom_query")]}}).map(n=>n.op),["custom_query"]);
});
