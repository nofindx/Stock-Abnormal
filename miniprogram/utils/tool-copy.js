// Presentation only. Preserve backend fields, state keys and calculation inputs.
const SAFE_LABEL = '无异动'
const RISK_NOTICE = '理财有风险，投资需谨慎'
const RULE_NOTICE = '本工具依据交易所公开规则对公开数据进行计算，结果不构成投资建议。'
const TOOL_DISCLAIMER = RISK_NOTICE + '\n' + RULE_NOTICE
function measurementText(value) {
  return String(value == null ? '' : value).replace(/异动预测/g, '规则测算').replace(/预测/g, '测算')
}
function statusLabel(value) {
  return ['安全', '状态安全', '暂无异动风险'].includes(value) ? SAFE_LABEL : value
}
module.exports = { SAFE_LABEL, RISK_NOTICE, RULE_NOTICE, TOOL_DISCLAIMER, measurementText, statusLabel }
