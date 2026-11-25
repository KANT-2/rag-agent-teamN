const assert=require('node:assert/strict');
async function verifyGraph(page) {
  const groups=await page.locator('.trace-route-group').evaluateAll(nodes=>nodes.map(node=>({x:node.getBoundingClientRect().x,stations:[...node.querySelectorAll('.trace-node')].map(item=>({code:item.dataset.code,name:item.innerText}))})));
  assert.ok(groups.length);
  for(let i=1;i<groups.length;i++)assert.ok(groups[i].x>groups[i-1].x,'route must always continue left to right');
  for(const group of groups) {
    assert.ok(group.stations.every(station=>station.name.includes('초')),'seconds on every station');
    if(group.stations.length>1)assert.ok(group.stations.some(station=>station.code.includes('dense')) && group.stations.some(station=>station.code.includes('bm25')));
  }
}
module.exports={verifyGraph};
