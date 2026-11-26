const assert=require('node:assert/strict');
async function verifyGraph(page) {
  const root=page.locator('#view-traces #trace-graph');
  const bounds=await root.boundingBox();
  const groups=await root.locator('.trace-route-group').evaluateAll(nodes=>nodes.map(node=>({x:node.getBoundingClientRect().x,y:node.getBoundingClientRect().y,right:node.getBoundingClientRect().right,bottom:node.getBoundingClientRect().bottom,stations:[...node.querySelectorAll('.trace-node')].map(item=>({code:item.dataset.code,name:item.innerText}))})));
  assert.ok(groups.length);
  const horizontal=await root.locator('.trace-route').evaluate(node=>getComputedStyle(node).gridTemplateColumns.split(' ').length>1);
  if(horizontal) {
    assert.equal(new Set(groups.map(group=>Math.round(group.y))).size,1,'desktop stations form one uninterrupted row');
  } else {
    for(let i=1;i<groups.length;i++) assert.ok(Math.abs(groups[i].y-groups[i-1].bottom)<1,'vertical track must continue without a gap');
    const track=await root.locator('.trace-route-group').first().evaluate(node=>getComputedStyle(node,'::before').backgroundColor);
    assert.notEqual(track,'rgba(0, 0, 0, 0)','a vertical connection must be drawn');
  }
  for(let i=1;i<groups.length;i++) {
    if(Math.abs(groups[i].y-groups[i-1].y)<1)assert.ok(groups[i].x>groups[i-1].x,'every row continues left to right');
    else { assert.ok(groups[i].y>groups[i-1].y,'next row must follow below');assert.ok(Math.abs(groups[i].x-groups[0].x)<1,'new rows restart on the left, never zigzag'); }
  }
  for(const group of groups) {
    assert.ok(group.x>=bounds.x-1 && group.right<=bounds.x+bounds.width+1,'all stations fit inside the viewport');
    assert.ok(group.stations.every(station=>station.name.includes('초')),'seconds on every station');
    if(group.stations.length>1)assert.ok(group.stations.some(station=>station.code.includes('dense')) && group.stations.some(station=>station.code.includes('bm25')));
  }
  const offsets=await root.locator('.trace-route-group').evaluateAll(nodes=>nodes.flatMap(group=>{const box=group.getBoundingClientRect(),line=getComputedStyle(group,'::before'),x=box.left+parseFloat(line.left)+parseFloat(line.width)/2;
    return [...group.querySelectorAll('.trace-station-ring')].map(ring=>{const r=ring.getBoundingClientRect();return Math.abs(r.left+r.width/2-x);});}));
  assert.ok(offsets.every(value=>value<1),`station circles sit on the centre of the track: ${offsets}`);
  assert.ok(bounds.y+bounds.height-Math.max(...groups.map(group=>group.bottom))<100,'no empty 150px strip below the route');
  const source=await page.locator('#trace-source').evaluate(node=>{
    const ctx=document.createElement('canvas').getContext('2d'),style=getComputedStyle(node);ctx.font=style.font;
    return {width:node.getBoundingClientRect().width,needed:Math.max(...[...node.options].map(option=>ctx.measureText(option.text).width))+parseFloat(style.paddingLeft)+parseFloat(style.paddingRight)+20};
  });
  assert.ok(source.width>=source.needed,'longest source option remains readable');
  assert.equal(await page.locator('#view-traces .file-list button[data-tip]').count(),0,'trace IDs are only in details');
}
module.exports={verifyGraph};
