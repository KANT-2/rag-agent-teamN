export function MeaningMarker({ marker, x, y, radius=5, ...props }) {
  const shared={...props,style:{...props.style,fill:marker.color}};
  if(marker.shape==='circle')return <circle {...shared} cx={x} cy={y} r={radius}/>;
  if(marker.shape==='square')return <rect {...shared} x={x-radius} y={y-radius} width={radius*2} height={radius*2}/>;
  const r=radius,third=r/3;
  const paths={
    triangle:`M${x} ${y-r}l${r} ${2*r}h${-2*r}z`,
    diamond:`M${x} ${y-r}l${r} ${r}l${-r} ${r}l${-r} ${-r}z`,
    plus:`M${x-third} ${y-r}h${2*third}v${2*third}h${2*third}v${2*third}h${-2*third}v${2*third}h${-2*third}v${-2*third}h${-2*third}v${-2*third}h${2*third}z`,
    hexagon:`M${x-r} ${y}l${r/2} ${-r}h${r}l${r/2} ${r}l${-r/2} ${r}h${-r}z`,
  };
  if(marker.shape==='cross')return <path {...shared} d={paths.plus} transform={`rotate(45 ${x} ${y})`}/>;
  if(marker.shape==='star') {
    const points=Array.from({length:10},(_,i)=>{const angle=i*Math.PI/5-Math.PI/2,length=i%2?r*.45:r;return `${x+Math.cos(angle)*length},${y+Math.sin(angle)*length}`;}).join(' ');
    return <polygon {...shared} points={points}/>;
  }
  return <path {...shared} d={paths[marker.shape]}/>;
}
