const exact=(v,keys)=>!!v&&typeof v==="object"&&!Array.isArray(v)&&Object.keys(v).sort().join(",")===keys;
const pin=v=>typeof v==="string"&&v.length===64&&/^[0-9a-f]{64}$/.test(v);
export const STATES=["not-provisioned","drafts-changed","provisioned","retry","reserved-unavailable","reserved-other","disposed-other","staged"];
export function readTarget(value) {
  if(!exact(value,"item,observation_pin,prepared_pin")||!Object.values(value).every(pin))
    throw Error("Invalid submission target");
  return value;
}
export function readRecovery(value) {
  if(!exact(value,"decision_pin,item,observation_pin,prepared_pin")||!Object.values(value).every(pin))
    throw Error("Invalid submission recovery reference");
  return value;
}
export function targetOf(ref) {
  return readTarget({item:ref.item,prepared_pin:ref.prepared_pin,observation_pin:ref.observation_pin});
}
export function matchesReceipt(receipt,target) {
  return exact(receipt,"corpus_ids,item_id,outcome,prepared_sha256,recorded_utc,request,schema,training_authorized")&&
    receipt.schema==="gobshite.youtube-review-disposition.v1"&&receipt.item_id===target.item&&
    receipt.prepared_sha256===target.prepared_pin&&receipt.outcome==="staged"&&receipt.training_authorized===false&&
    typeof receipt.recorded_utc==="string"&&/(?:Z|[+-]\d{2}:\d{2})$/.test(receipt.recorded_utc)&&Number.isFinite(Date.parse(receipt.recorded_utc))&&
    Array.isArray(receipt.corpus_ids)&&receipt.corpus_ids.length>=1&&receipt.corpus_ids.length<=128&&
    receipt.corpus_ids.every(pin)&&new Set(receipt.corpus_ids).size===receipt.corpus_ids.length&&
    exact(receipt.request,"action,evidence_sha256,inputs_sha256,reason")&&receipt.request.action==="stage"&&
    receipt.request.evidence_sha256===target.observation_pin&&pin(receipt.request.inputs_sha256)&&receipt.request.reason===null;
}
/** @param {string|null} [expected] */
export function readStageStatus(value,target,expected=null) {
  readTarget(target);
  if(!exact(value,"decision_sha256,receipt,state,training_authorized")||!STATES.includes(value.state)||
      value.training_authorized!==false||(value.state==="not-provisioned"?value.decision_sha256!==null:!pin(value.decision_sha256))||
      (value.state==="staged"?!matchesReceipt(value.receipt,target):value.receipt!==null))
    throw Error("Invalid submission status");
  if(expected!==null&&value.decision_sha256!==expected)
    throw Error("Host decision is missing or has changed. Keep the original recovery reference.");
  return value;
}
export function readStageReceipt(value,ref) {
  readRecovery(ref);
  if(!exact(value,"decision_sha256,receipt,training_authorized")||value.training_authorized!==false||
      value.decision_sha256!==ref.decision_pin||!matchesReceipt(value.receipt,targetOf(ref)))
    throw Error("Submission receipt could not be verified");
  return value.receipt;
}
export function canSubmit(status,{dirty,mismatch,ready,recovering,busy}) {
  if(busy||!status||dirty||mismatch)return false;
  return status.state==="retry"||(status.state==="provisioned"&&(recovering||ready));
}
