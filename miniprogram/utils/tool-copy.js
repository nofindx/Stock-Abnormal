// Presentation only. Preserve backend fields, state keys and calculation inputs.
const SAFE_LABEL = '无异动'
const RISK_NOTICE = '理财有风险，投资需谨慎。'
const RULE_NOTICE = '本工具依公开规则与数据进行测算，结果不构成投资建议。'
const DISCLAIMER_LINES = [RULE_NOTICE, RISK_NOTICE]
const TOOL_DISCLAIMER = DISCLAIMER_LINES.join('\n')
function measurementText(value) {
  return String(value == null ? '' : value).replace(/异动预测/g, '规则测算').replace(/预测/g, '测算')
}
function statusLabel(value) {
  return ['安全', '状态安全', '暂无异动风险'].includes(value) ? SAFE_LABEL : value
}
module.exports = { SAFE_LABEL, RISK_NOTICE, RULE_NOTICE, DISCLAIMER_LINES, TOOL_DISCLAIMER, measurementText, statusLabel }
