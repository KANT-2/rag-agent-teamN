/** Preserve response assertions even when the triggering action fails first. */
function guardResponseWaits(page) {
  const wait=page.waitForResponse.bind(page);
  page.waitForResponse=(...args)=>{
    const pending=wait(...args);
    // Observe abandoned waits so Node can finish screenshots and the JSON report.
    // Return the original promise: awaiting it still rejects on a missing response.
    pending.catch(()=>{});
    return pending;
  };
}
async function responseDuring(page,predicate,action) {
  return (await Promise.all([page.waitForResponse(predicate),Promise.resolve().then(action)]))[0];
}
module.exports={guardResponseWaits,responseDuring};
