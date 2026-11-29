import { Fragment, useState } from "react";
import { useReplayContent } from "../lib/hooks.js";
import { flowLabel, reasonLabel } from "../lib/labels.js";
import { filteredHref, stageBandLabel } from "../lib/question-filters.js";
import { recordTabHref } from "../lib/router.js";
import { stageRankTone, usePlotWidth } from "./ChartPrimitives.jsx";
import { Button, LoadState, Panel, SectionHeading, TabBar } from "./ui.jsx";

const sum = counts => Object.values(counts).reduce((total, n) => total + n, 0);

function StageChip({id, stage}) {
  const label = flowLabel(stage.key);
  if (!stage.measured) return <div className="retention-chip is-unmeasured"><strong>{label}</strong>
    <small>{stage.recorded ? "판별 불가" : "기록되지 않음"}</small></div>;
  return <a className="retention-chip" href={filteredHref(id,stage.key,"retained","yes")}
    aria-label={`${label} · 남은 문항 ${stage.retained} / ${stage.measured} · 문항 목록 보기`}>
    <strong>{label}</strong><small>남은 문항</small>
    <span className="retention-count"><b>{stage.retained}</b> / {stage.measured}</span>
  </a>;
}

function lossHref(id, stage) {
  const reasons = Object.keys(stage.losses);
  return reasons.length===1 ? filteredHref(id,stage.key,"loss",reasons[0]) : filteredHref(id,stage.key,"stage_loss","all");
}

function StageLoss({id, stage, largest}) {
  const losses = Object.entries(stage.losses).sort((a,b) => b[1]-a[1]);
  const n = sum(stage.losses);
  const label = flowLabel(stage.key)+" · 이 단계에서 탈락";
  const reason = losses.map(([key,count]) => reasonLabel(key)+" "+count+"문항").join(" · ");
  const peak = n>0 && n===largest;
  const number = n ? "−"+n : stage.loss_measured ? "0" : "—";
  const marker = <><span className="loss-number">{number}</span><span aria-hidden="true">→</span></>;
  if (!n) return <span className="retention-edge"><span className="sr-only">{label} · </span>{marker}</span>;
  return <div className={"retention-edge loss-chip"+(peak?" peak-loss":"")}>
    <a href={lossHref(id,stage)} aria-label={`${peak?"최다 탈락 · ":""}${label} ${n}문항 · ${reason} · 문항 목록 보기`}
      data-tip={reason}>{marker}</a>
    <button type="button" className="loss-caption" data-tip={reason} aria-label={"탈락 사유 · "+reason}>
      <span>{reasonLabel(losses[0][0])}{losses.length>1 && " 외"}</span></button>
  </div>;
}

function RetentionStrip({id, stages}) {
  const [viewport,width] = usePlotWidth(), [strip,stripWidth] = usePlotWidth();
  const scrollable = stripWidth > width+1;
  const columns = [];
  for (const stage of stages) {
    const previous = columns.at(-1);
    if (stage.kind==="retrieve" && previous?.[0].kind==="retrieve") previous.push(stage);
    else columns.push([stage]);
  }
  const largest = Math.max(...stages.map(s => sum(s.losses)));
  const peak = largest>0 && stages.find(s=>sum(s.losses)===largest);
  return <><div ref={viewport} className="retention-scroll" role="region" tabIndex={scrollable?0:undefined} aria-label="검색 단계별 남은 문항과 손실">
    <div ref={strip} className="retention-strip">{columns.map((column,i) => {
      const first = column[0], parallel = column.length>1;
      const connected = i>0 && columns[i-1].some(s => first.parents.includes(s.key));
      return <Fragment key={first.key}>
        {connected && <StageLoss id={id} stage={first} largest={largest}/>}
        <div className={"retention-column"+(parallel?" parallel-inputs":"")}
          role={parallel?"group":undefined} aria-label={parallel?"병렬 검색 입력":undefined}>
          {column.map(stage=><div className="retention-lane" key={stage.key}><StageChip id={id} stage={stage}/></div>)}
        </div>
      </Fragment>;
    })}</div>
  </div>
    {scrollable && <div className="retention-navigation"><span>좌우로 이동해 다음 단계 보기 →</span>
      {peak && <a className="peak-loss" href={lossHref(id,peak)}>최다 탈락 · {flowLabel(peak.key)} −{largest}</a>}
    </div>}
  </>;
}

function ParentCount({stage, parent}) {
  if (!parent?.measured) return <small>기준 기록되지 않음</small>;
  const delta = stage.measured ? stage.retained-parent.retained : null;
  return <small>기준 {parent.retained} / {parent.measured}
    {delta!=null && ` · Δ ${delta>0?"+":""}${delta}`}</small>;
}

function RankDistribution({id, data, previous}) {
  const [unit,setUnit] = useState("questions");
  const perEvidence = unit==="evidence", field=perEvidence?"evidence_bins":"rank_bins";
  const facet=perEvidence?"evidence_band":"stage_band", bands=data.rank_bands;
  const parents = new Map(previous?.stages.map(s=>[s.key,s]));
  const parentOnly = previous?.stages.filter(s=>s.recorded && !data.stages.some(row=>row.key===s.key));
  return <section className="rank-distribution">
    <h3>단계별 순위 분포</h3>
    <TabBar label="순위 분포 집계 단위" value={unit} onChange={setUnit}
      options={[["questions","문항별 첫 근거"],["evidence","개별 정답 근거"]]}/>
    <table className="viz-heatmap stage-rank-table">
      <caption>{perEvidence?"구간별 근거 수 · 한 문항에 여러 근거가 있을 수 있습니다.":"첫 정답 근거의 순위 구간별 문항 수"}
        {" · 숫자를 선택하면 해당 문항을 엽니다."}</caption>
      <thead><tr><th scope="col">검색 단계</th>{bands.map(band=><th scope="col" key={band}>{band==="miss"?"없음":band}</th>)}</tr></thead>
      <tbody>{data.stages.map(stage=>{
        const name=flowLabel(stage.key), bins=stage[field];
        const measured = perEvidence ? stage.evidence_measured : stage.measured;
        const uncertain = bins && measured-sum(bins);
        return <tr key={stage.key}><th scope="row">{name}
          {previous && <ParentCount stage={stage} parent={parents.get(stage.key)}/>}
          {uncertain>0 && <small>순위 미확정 {uncertain}{perEvidence?"개":"문항"}</small>}
        </th>
          {!stage.recorded || !bins || !measured ? <td colSpan={bands.length} className="rank-unavailable">
            {!stage.recorded?"기록되지 않음":!bins?"인용 여부만 평가":"순위 판별 불가"}</td> :
            bands.map(band=>{
              const count=bins[band] || 0;
              return <td key={band}>{count ? <a data-rank={stageRankTone[band]}
                href={filteredHref(id,stage.key,facet,band)}
                aria-label={`${name} · ${stageBandLabel(band)} · ${perEvidence?"근거 ":""}${count}${perEvidence?"개":"문항"} · 문항 목록 보기`}>{count}</a> :
                <span className="rank-zero">0</span>}</td>;
            })}
        </tr>;
      })}
      {parentOnly?.map(s=><tr key={s.key}><th scope="row">{flowLabel(s.key)}<small>기준 {s.retained} / {s.measured}</small></th>
        <td colSpan={bands.length} className="rank-unavailable">기준에만 기록된 단계</td></tr>)}</tbody>
    </table>
    {data.stages.filter(s=>Object.keys(s.losses).length>1).map(s=><div className="retention-reasons" key={s.key}>
      <strong>{flowLabel(s.key)} · 이 단계에서 탈락</strong>
      {Object.entries(s.losses).map(([reason,n])=><Button size="small" key={reason}
        href={filteredHref(id,s.key,"loss",reason)}>{reasonLabel(reason)} {n}문항</Button>)}
    </div>)}
  </section>;
}

export function StageRetention({id,baseline,reportParent,compact=false}) {
  const state=useReplayContent(id,"pipeline");
  const showParent=!!baseline && !compact;
  const previous=useReplayContent(baseline,"pipeline",{}, {enabled:showParent});
  const data=state.data, measured=data?.stages.some(s=>s.measured);
  const subtitle=data && [
    `전체 ${data.total}문항 중 정답 쪽·청크 지정 ${data.labeled}문항`,
    measured ? "화살표는 이 단계에서 정답 근거가 모두 탈락한 문항 수" :
      data.labeled ? "단계별 잔존을 판별할 수 있는 출력이 기록되지 않음" : "정답 근거 미지정으로 잔존 판별 불가",
    reportParent && !compact && "기준 기록에 문항별 단계 없음",
  ].filter(Boolean).join(" · ");
  return <Panel className="viz-panel pipeline-summary">
    <SectionHeading title={compact?"검색 단계 요약":"단계별 정답 근거 잔존"} description={subtitle}>
      {compact && <a className="text-action" href={recordTabHref(id,"stages")}>단계별 입출력에서 자세히 →</a>}
    </SectionHeading>
    <LoadState {...state} retry={state.reload}>단계별 검색 결과를 읽는 중입니다.</LoadState>
    {measured && <RetentionStrip id={id} stages={data.stages}/>}
    {!compact && data?.labeled>0 && <>
      {showParent && <LoadState {...previous} retry={previous.reload}>기준 기록의 단계 집계를 읽는 중입니다.</LoadState>}
      <RankDistribution id={id} data={data} previous={showParent ? previous.data : null}/>
    </>}
  </Panel>;
}
