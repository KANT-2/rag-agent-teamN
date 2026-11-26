import { api } from '../../lib/api.js';
import { useAsync } from '../../lib/hooks.js';
import { operators } from '../../lib/resources.js';
import { fieldPathLabel, STAGE_SETTING_LABELS } from '../../lib/labels.js';
import { displayName } from '../../lib/format.js';
import { operatorIndex } from '../../lib/pipeline.js';
import { LoadState } from '../../components/ui.jsx';

function valueText(value) {
  if (value == null || value === '') return '없음';
  if (typeof value === 'boolean') return value ? '켜짐' : '꺼짐';
  if (Array.isArray(value)) return value.length ? value.map(valueText).join(', ') : '없음';
  if (typeof value === 'object') return Object.entries(value).map(([key,item]) => `${fieldPathLabel(key)}: ${valueText(item)}`).join('\n');
  return String(value);
}

function Values({ values, schema }) {
  return <dl className="experiment-setting-values">{Object.entries(values || {}).map(([key,value]) =>
    <div key={key}><dt>{schema?.properties?.[key]?.title || fieldPathLabel(key)}</dt>
      <dd>{key.endsWith('_ref') ? '저장된 입력 사용' : valueText(value)}</dd></div>)}</dl>;
}

function OperatorSettings({ step, slot, ops }) {
  if (!step) return <p className="faint">사용 안 함</p>;
  const info = ops.info(slot,step.op);
  return <div className="experiment-setting-operator"><strong>{displayName(info?.label || step.op)}</strong>
    <Values values={step.params} schema={info?.schema} />
  </div>;
}

export function ExperimentSettings({ experiment }) {
  const catalog = operators.use();
  const request = useAsync(signal => api('/experiments/plan/base',{method:'POST',body:{base_experiment:experiment.experiment_id},signal}),[experiment.experiment_id]);
  const ops = operatorIndex(catalog.data);
  return <div className="experiment-settings-readonly"><h3>{displayName(experiment.name)}의 설정</h3>
    <LoadState loading={request.loading || catalog.loading} error={request.error || catalog.error} retry={() => {request.reload();operators.reload();}}>설정을 불러오는 중입니다.</LoadState>
    {request.data?.workflow.map(stage => <section key={stage.key}><h4>{STAGE_SETTING_LABELS[stage.key]}</h4>
      {stage.kind === 'fields' ? <Values values={stage.config} schema={stage.schema} />
        : stage.kind === 'chunking' ? stage.config.levels.map((level,i) => <div key={level.name}>
          {stage.config.levels.length > 1 && <h5>{i+1}번째 조각 크기</h5>}
          {level.steps.map((step,j) => <OperatorSettings key={j} step={step} slot={stage.slot} ops={ops} />)}
        </div>)
        : stage.kind === 'list' ? stage.config.steps.length ? stage.config.steps.map((step,i) => <OperatorSettings key={i} step={step} slot={stage.slot} ops={ops} />) : <p className="faint">사용 안 함</p>
        : <><OperatorSettings step={['optional','fusion'].includes(stage.kind) ? stage.config.step : stage.config} slot={stage.slot} ops={ops} />
          {stage.kind === 'fusion' && <Values values={{top_k:stage.config.top_k}} schema={stage.schema} />}</>}
    </section>)}
  </div>;
}
