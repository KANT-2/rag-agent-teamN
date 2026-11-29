import { recordTabHref } from "./router.js";

export function questionFilter(params) {
  if (params.has("flowFilter")) return {
    facet:params.get("flowFilter"), value:params.get("flowValue"), path:params.get("flowStage"),
  };
  if (params.has("answerTransition")) return {facet:"answer_change",value:params.get("answerTransition")};
  if (params.has("mapValue")) return {facet:params.get("mapMode") || "rank_band",value:params.get("mapValue")};
  return {};
}

export const resetQuestion = {questionId:null,questionRepeat:null,questionPage:1,rank:null,reading:null};
export const resetFlow = {flowFilter:null,flowValue:null,flowStage:null};
export function mapParams(mode, value) {
  return {...resetFlow,...resetQuestion,rankFrom:null,rankTo:null,mapMode:mode,mapValue:mode==="answer_change"?null:value,
    answerTransition:mode==="answer_change"?value:null};
}
export function filteredHref(id, stage, facet, value) {
  return recordTabHref(id,"questions",{...resetQuestion,questionSearch:null,mapValue:null,answerTransition:null,
    flowStage:stage,flowFilter:facet,flowValue:value,reading:"list"});
}
export const pageAt = position => Math.floor(position/10)+1;
export const rankText = rank => rank == null ? "없음" : rank+"위";
export const stageBandLabel = band => band === "miss" ? "근거 없음" : band === "21+" ? "21위 이상" : band+"위";
export const rankChanged = row => row.rank_change==="improved" || row.rank_change==="regressed";
export const inRankCell = (row,from,to) => rankChanged(row) && row.before_rank_band===from && row.rank_band===to;
