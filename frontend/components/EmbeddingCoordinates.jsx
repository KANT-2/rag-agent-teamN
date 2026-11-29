import { FriendlyError } from "./FriendlyError.jsx";
import { sizeLabel } from "../lib/format.js";
import { TextInput } from "./form.jsx";
import { fmtPercent } from "../lib/format.js";
import {useCallback,useEffect,useMemo,useRef,useState} from 'react';
import {api} from '../lib/api.js';
import {useAsync} from '../lib/hooks.js';
import { Button, Empty, LoadState, TabBar } from "./ui.jsx";

const SERIES_COUNT = 6;
function plotPalette(canvas) {
 const styles = getComputedStyle(canvas);
 return Array.from({length: SERIES_COUNT}, (_, i) => styles.getPropertyValue(`--series-${i}`).trim());
}
const axisFmt=n=>n!==0&&(Math.abs(n)<.01||Math.abs(n)>=10000)?n.toExponential(1):Number(n.toPrecision(3)).toString();
const fmt=n=>Number.isFinite(n)?Number(n.toPrecision(5)).toLocaleString('ko',{maximumFractionDigits:7}):'—';
const pct=n=>Number.isFinite(n)?fmtPercent(n):'—';
const clamp=(n,lo,hi)=>Math.max(lo,Math.min(hi,n));
function extent(values){let min=Infinity,max=-Infinity;for(const value of values){if(value<min)min=value;if(value>max)max=value;}if(!Number.isFinite(min)||!Number.isFinite(max))return [-1,1];const pad=(max-min)*.07||Math.abs(max)*.07||1;return [min-pad,max+pad];}
function project(v,min,max,start,end){return start+(v-min)/(max-min)*(end-start);}
function frame(ctx,w,h,{xlim,ylim,xlabel,ylabel,integerX=false,singleX=false}){
 const area={left:70,right:w-18,top:20,bottom:h-48,xlim,ylim};
 const styles=getComputedStyle(ctx.canvas),ink=styles.getPropertyValue('--coordinate-ink').trim(),rule=styles.getPropertyValue('--coordinate-rule').trim();
 ctx.font='12px sans-serif';ctx.textBaseline='middle';ctx.lineWidth=1;
 const xSteps=w<430?2:4;
 for(let i=0;i<=4;i++){
  const y=area.bottom-(area.bottom-area.top)*i/4;
  ctx.strokeStyle=rule;ctx.beginPath();ctx.moveTo(area.left,y);ctx.lineTo(area.right,y);ctx.stroke();
  ctx.fillStyle=ink;ctx.textAlign='right';ctx.fillText(axisFmt(ylim[0]+(ylim[1]-ylim[0])*i/4),area.left-8,y);
 }
 for(let i=0;i<=xSteps;i++){
  const x=area.left+(area.right-area.left)*i/xSteps;
  ctx.strokeStyle=rule;ctx.beginPath();ctx.moveTo(x,area.top);ctx.lineTo(x,area.bottom);ctx.stroke();
  ctx.fillStyle=ink;ctx.textAlign='center';const tick=xlim[0]+(xlim[1]-xlim[0])*i/xSteps;if(!singleX||i===Math.floor(xSteps/2))ctx.fillText(singleX?'0':integerX?String(Math.round(tick)):axisFmt(tick),x,area.bottom+16);
 }
 ctx.fillStyle=ink;ctx.font='13px sans-serif';ctx.textAlign='center';ctx.fillText(xlabel,(area.left+area.right)/2,h-8);ctx.save();ctx.translate(13,(area.top+area.bottom)/2);ctx.rotate(-Math.PI/2);ctx.fillText(ylabel,0,0);ctx.restore();return area;
}
function usePlot(draw){
 const ref=useRef(null),geometry=useRef(null);
 useEffect(()=>{const canvas=ref.current;if(!canvas)return;const paint=()=>{const box=canvas.getBoundingClientRect(),ratio=Math.min(devicePixelRatio||1,2),w=Math.max(1,box.width),h=box.height||330;canvas.width=Math.round(w*ratio);canvas.height=Math.round(h*ratio);const ctx=canvas.getContext('2d');ctx.setTransform(ratio,0,0,ratio,0,0);ctx.clearRect(0,0,w,h);geometry.current=draw(ctx,w,h);};paint();const observer=new ResizeObserver(paint);observer.observe(canvas);const changes=new MutationObserver(paint);changes.observe(document.documentElement,{attributes:true,attributeFilter:['class','data-theme']});const scheme=matchMedia('(prefers-color-scheme: dark)');scheme.addEventListener('change',paint);return()=>{observer.disconnect();changes.disconnect();scheme.removeEventListener('change',paint);};},[draw]);
 return [ref,geometry];
}
function ScatterPlot({points,selectedRow,onSelectRow,colors,variance,selectedMetadata}){
 const [hover,setHover]=useState(null),pointLayer=useRef(null);
 useEffect(()=>setHover(null),[selectedRow]);
 const xlim=useMemo(()=>extent(points.map(p=>p.x)),[points]),ylim=useMemo(()=>extent(points.map(p=>p.y)),[points]);
 const draw=useCallback((ctx,w,h)=>{const area=frame(ctx,w,h,{xlim,ylim,xlabel:`PC1 · 설명 분산 ${pct(variance?.[0])}`,ylabel:`PC2 · ${pct(variance?.[1])}`});const position=p=>[project(p.x,...xlim,area.left,area.right),project(p.y,...ylim,area.bottom,area.top)];
  const palette = plotPalette(ctx.canvas);
  const cached=pointLayer.current;
  if(!cached||cached.points!==points||cached.colors!==colors||cached.w!==w||cached.h!==h){
   const layer=document.createElement('canvas'),ratio=Math.min(devicePixelRatio||1,2);layer.width=Math.ceil(w*ratio);layer.height=Math.ceil(h*ratio);const background=layer.getContext('2d');background.setTransform(ratio,0,0,ratio,0,0);background.globalAlpha=.8;
   for(const point of points){const [x,y]=position(point);background.fillStyle=palette[colors[point.source_file||'출처 정보 없음']];background.beginPath();background.arc(x,y,2.5,0,Math.PI*2);background.fill();}
   pointLayer.current={canvas:layer,points,colors,w,h};
  }
  ctx.drawImage(pointLayer.current.canvas,0,0,w,h);ctx.globalAlpha=1;
  for(const row of [hover,selectedRow]){const point=points.find(p=>p.row===row);if(!point)continue;const [x,y]=position(point);ctx.beginPath();ctx.arc(x,y,row===selectedRow?7:5,0,Math.PI*2);ctx.lineWidth=3;ctx.strokeStyle=row===selectedRow?(getComputedStyle(ctx.canvas).getPropertyValue('--coordinate-ink').trim()):getComputedStyle(ctx.canvas).getPropertyValue('--white').trim();ctx.stroke();ctx.beginPath();ctx.arc(x,y,3,0,Math.PI*2);ctx.fillStyle=palette[colors[point.source_file||'출처 정보 없음']];ctx.fill();}return area;
 },[points,xlim,ylim,selectedRow,hover,colors,variance]);
 const [canvas,geometry]=usePlot(draw);
 const nearest=event=>{const area=geometry.current;if(!area)return null;const box=canvas.current.getBoundingClientRect(),x=event.clientX-box.left,y=event.clientY-box.top;let found=null,distance=14*14;for(const point of points){const px=project(point.x,...xlim,area.left,area.right),py=project(point.y,...ylim,area.bottom,area.top),d=(px-x)**2+(py-y)**2;if(d<=distance){distance=d;found=point.row;}}return found;};
 const keyDown=e=>{const i=points.findIndex(p=>p.row===selectedRow);let next;if(e.key==='ArrowRight'||e.key==='ArrowDown')next=points[Math.min(points.length-1,i+1)];else if(e.key==='ArrowLeft'||e.key==='ArrowUp')next=points[Math.max(0,i-1)];else if(e.key==='Home')next=points[0];else if(e.key==='End')next=points.at(-1);if(next){e.preventDefault();onSelectRow(next.row);}};
 const point=points.find(p=>p.row===(hover??selectedRow));
 const pages=point?.row===selectedRow?selectedMetadata?.pdf_pages:point?.pdf_pages;
 return <><canvas ref={canvas} className="coordinate-canvas" tabIndex={0} role="img" aria-label={`벡터 PCA 좌표 분포. 점 ${points.length}개. 선택 벡터 ${selectedRow+1}번. 화살표 키로 벡터를 바꿀 수 있습니다.`} onKeyDown={keyDown} onPointerMove={e=>setHover(nearest(e))} onPointerLeave={()=>setHover(null)} onClick={e=>{const row=nearest(e);if(row!==null)onSelectRow(row);}}/><div className="coordinate-point-info" role="status">{point?<><strong>{hover!==null?'가리킨':'선택한'} 벡터 #{point.row+1}</strong><span>{point.source_file||'출처 정보 없음'}{pages?.length?` · PDF ${pages.join(', ')}쪽`:''}</span><span>PC1 {fmt(point.x)} · PC2 {fmt(point.y)}</span></>:<span>선택한 벡터 #{selectedRow+1}은 표시 표본 밖에 있습니다. 아래에서 해당 벡터의 원문과 값을 확인할 수 있습니다.</span>}</div></>;
}
function DimensionPlot({vector=[],row}){
 const [dimension,setDimension]=useState(0),[hover,setHover]=useState(null);const last=Math.max(0,vector.length-1),selected=clamp(dimension,0,last),active=hover??selected;
 useEffect(()=>{setHover(null);},[row]);
 const values=useMemo(()=>vector.filter(Number.isFinite),[vector]),ylim=useMemo(()=>extent(values),[values]);
 const draw=useCallback((ctx,w,h)=>{const area=frame(ctx,w,h,{xlim:last?[0,last]:[-1,1],ylim,xlabel:'차원 번호 · 0부터 시작',ylabel:'실제 좌표값',integerX:true,singleX:!last});const position=(v,i)=>[project(i,last?0:-1,last||1,area.left,area.right),project(v,...ylim,area.bottom,area.top)];const accent=getComputedStyle(ctx.canvas).getPropertyValue('--coordinate-accent').trim();ctx.strokeStyle=accent;ctx.lineWidth=1;ctx.globalAlpha=.45;ctx.beginPath();let started=false;vector.forEach((v,i)=>{if(!Number.isFinite(v)){started=false;return;}const [x,y]=position(v,i);if(started)ctx.lineTo(x,y);else ctx.moveTo(x,y);started=true;});ctx.stroke();ctx.globalAlpha=.8;ctx.fillStyle=accent;vector.forEach((v,i)=>{if(!Number.isFinite(v))return;const [x,y]=position(v,i);ctx.beginPath();ctx.arc(x,y,1.6,0,Math.PI*2);ctx.fill();});ctx.globalAlpha=1;if(Number.isFinite(vector[active])){const [x,y]=position(vector[active],active);ctx.strokeStyle=getComputedStyle(ctx.canvas).getPropertyValue('--series-1').trim();ctx.lineWidth=2;ctx.beginPath();ctx.arc(x,y,5,0,Math.PI*2);ctx.stroke();}return area;},[vector,last,ylim,active]);
 const [canvas,geometry]=usePlot(draw);
 const at=e=>{const area=geometry.current;if(!area)return selected;const box=canvas.current.getBoundingClientRect();return clamp(Math.round((e.clientX-box.left-area.left)/(area.right-area.left)*last),0,last);};
 if(!values.length)return <Empty>이 벡터에는 표시할 유효 좌표값이 없습니다.</Empty>;
 return <><div className="coordinate-row-picker"><label>차원 번호 <TextInput aria-label="차원 번호" type="number" min="0" max={last} value={selected} onChange={e=>{if(e.target.value!=='')setDimension(clamp(Math.trunc(Number(e.target.value)),0,last));}}/></label><span>0–{last.toLocaleString('ko')}</span><strong>좌표값 {Number.isFinite(vector[active])?vector[active].toPrecision(8):'유효한 값 없음'}</strong></div><canvas ref={canvas} className="coordinate-canvas" tabIndex={0} role="img" aria-label={`벡터 ${row+1}번의 실제 ${vector.length}차원 좌표값. 가로축 차원 번호, 세로축 저장된 값. 화살표 키로 차원을 바꿀 수 있습니다.`} onPointerMove={e=>setHover(at(e))} onPointerLeave={()=>setHover(null)} onClick={e=>{setDimension(at(e));setHover(null);}} onKeyDown={e=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();setDimension(e.key==='Home'?0:e.key==='End'?last:clamp(selected+(e.key==='ArrowLeft'?-1:1),0,last));setHover(null);}}}/><p className="coordinate-help">선택 벡터의 저장된 값을 차원별로 표시합니다. 점을 누르거나 차원 번호·화살표 키로 정확한 값을 확인하세요. 차원마다 고유한 단어나 의미가 정해져 있지는 않습니다.</p></>;
}
export function EmbeddingCoordinates({id,path,selectedRow=0,onSelectRow,vector,onCompare,selectedMetadata,assetBytes,vectorCount}){
 const [view,setView]=useState('projection');
 const data=useAsync(signal=>api(`/replays/${id}/vector-projection`,{signal,query:{path,compact:true,preview:true}}),[id,path],{keep:false});
 const projection=data.data,points=useMemo(()=>(projection?.format==='xy_source'?projection.points.map((point,index)=>({row:projection.row_indices?.[index]??index,x:point[0],y:point[1],source_file:projection.sources?.[point[2]]?.source_file})):projection?.points||[]).filter(point=>Number.isFinite(point.x)&&Number.isFinite(point.y)),[projection]);
 const colors=useMemo(()=>Object.fromEntries([...new Set(points.map(p=>p.source_file||'출처 정보 없음'))].sort().map((file,i)=>[file,i % SERIES_COUNT])),[points]);
 const count=projection?.shape?.[0]??projection?.total??0,total=projection?.shape?.[1],row=clamp(selectedRow,0,Math.max(0,count-1));
 return <section className="embedding-coordinates" aria-label="임베딩 좌표 분포"><div className="coordinate-heading"><div><h3>좌표 분포</h3><p>전체 벡터의 관계와 선택한 벡터의 실제 좌표값을 확인합니다.</p></div><Button onClick={onCompare} disabled={!vector}>선택 벡터와 문서 비교</Button></div><TabBar label="좌표 분포 종류" value={view} onChange={setView}
    options={[['projection', '전체 벡터 · PCA'], ['dimensions', '선택 벡터 · 차원별 값']]}/>
 {view==='projection'?<><LoadState loading={data.loading}>저장된 벡터의 로컬 PCA 좌표를 준비하고 있습니다. 처음 열면 수 초가 걸릴 수 있습니다.</LoadState>
 {data.error&&<FriendlyError><strong>벡터 좌표를 준비하지 못했습니다.</strong><p>{data.error.message}</p>
 <p>{vectorCount!=null?`벡터 ${vectorCount.toLocaleString("ko")}개 · `:""}파일 {sizeLabel(assetBytes)}</p>
 <div className="actions"><Button onClick={data.reload}>다시 시도</Button><Button onClick={()=>setView("dimensions")}>선택 벡터 차원별 값 보기</Button></div></FriendlyError>}{projection&&<>{points.length?<><p className="coordinate-help">{projection.sampled ? `전체 ${count.toLocaleString("ko")}개 중 ${points.length.toLocaleString("ko")}개 균등 표본 (로컬 전체 계산 한도)` : `전체 ${count.toLocaleString("ko")}개 벡터`} · {projection.approximate ? "근사 PCA" : "PCA"} · 파일 {sizeLabel(projection.asset_bytes??assetBytes)}</p><div className="coordinate-row-picker"><label>벡터 번호 <TextInput aria-label="벡터 번호" type="number" min="1" max={count} value={row+1} onChange={e=>{if(e.target.value!=='')onSelectRow(clamp(Math.trunc(Number(e.target.value))-1,0,count-1));}}/></label><span>/ {count.toLocaleString('ko')}개</span><Button size="small" disabled={row<=0} onClick={()=>onSelectRow(row-1)}>이전 벡터</Button><Button size="small" disabled={row>=count-1} onClick={()=>onSelectRow(row+1)}>다음 벡터</Button></div><ScatterPlot points={points} colors={colors} selectedRow={selectedRow} onSelectRow={onSelectRow} variance={projection.explained_variance_ratio} selectedMetadata={selectedMetadata}/>{projection.metadata_note&&<p className="notice">{projection.metadata_note}</p>}<div className="coordinate-legend" aria-label="문서별 점 색상">{Object.entries(colors).map(([file,color])=><span key={file}><i data-series={color} aria-hidden="true"/>{file}</span>)}</div><p className="coordinate-help">점 하나는 저장된 임베딩 벡터 한 행입니다. {total?`${total.toLocaleString('ko')}차원`:'원본 벡터'}을 PCA로 2차원에 투영했습니다. 가까운 점은 이 투영에서 비슷한 위치이며, 원래 벡터의 모든 거리나 검색 순위를 그대로 나타내지는 않습니다.</p><p className="coordinate-help">PC1·PC2가 보존한 분산은 각각 {pct(projection.explained_variance_ratio?.[0])}, {pct(projection.explained_variance_ratio?.[1])}입니다. 점을 누르거나 벡터 번호·화살표 키로 선택하면 아래 임베딩 입력과 원문도 같은 행으로 바뀝니다.</p>{projection.degenerate==='constant'&&<p className="coordinate-help">벡터 값에 차이가 없어 모든 점이 같은 좌표에 포개집니다.</p>}{projection.degenerate==='single_row'&&<p className="coordinate-help">벡터가 하나이므로 비교할 분산이 없어 좌표를 0으로 표시합니다.</p>}</>:<Empty>저장된 벡터 좌표가 없습니다.</Empty>}</>}</>:vector?<DimensionPlot key={path} vector={vector} row={selectedRow}/>:<Empty>벡터를 선택하면 차원별 값을 볼 수 있습니다.</Empty>}
 </section>;
}
