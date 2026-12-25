import React, {useCallback, useEffect, useMemo, useState} from 'react';
import {wsBridge} from '../ws/bridge';
import {apiGet} from '../api/client';

interface ParamItem {
  key: string;
  type: string;
  value: unknown;
  common: boolean;
}

interface NodeItem {
  id: string;
  label: string;
  op: string;
  params: ParamItem[];
}

interface FlowItem {
  name: string;
  nodes: NodeItem[];
}

interface Props {
  refreshKey: number;
}

const NUMERIC_TYPES = ['unsignedInteger', 'integer', 'int', 'floatingPoint', 'float', 'double', 'number'];

const PARAM_LABELS: Record<string, string> = {
  threshold: '阈值',
  offset: '偏移量',
  method: '分割方式',
  invert: '反相输出',
  min_area: '最小面积',
  max_area: '最大面积',
  minArea: '最小面积',
  maxArea: '最大面积',
  font_size: '字号',
  opacity: '不透明度',
  result_text: '结果文本',
  ng_color: 'NG 颜色',
  ok_color: 'OK 颜色',
  draw_contour: '绘制轮廓',
  draw_rotated_rect: '绘制旋转框',
  array_separator: '数组分隔符',
  element_separator: '元素分隔符',
  font_name: '字体名称',
  text_x: '文本 X 坐标',
  text_y: '文本 Y 坐标',
};

const METHOD_LABELS: Record<string, string> = {
  otsu: 'otsu · 大津法',
  adaptive: 'adaptive · 自适应',
  manual: 'manual · 手动阈值',
};

export default function ParamsPanel({refreshKey}: Props) {
  const [flows, setFlows] = useState<FlowItem[]>([]);
  const [flowName, setFlowName] = useState('');
  const [nodeId, setNodeId] = useState('');
  const [showAll, setShowAll] = useState(false);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [loaded, setLoaded] = useState(false);

  const load = useCallback(async () => {
    try {
      const j = await apiGet<{flows?: FlowItem[]}>('/api/params');
      if (Array.isArray(j.flows)) {
        setFlows(j.flows);
        setLoaded(true);
      }
    } catch (e) {
      console.error('load params failed', e);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load, refreshKey]);

  useEffect(() => {
    return wsBridge.subscribe((env) => {
      if (env.type === 'params_changed') {
        load();
      }
    });
  }, [load]);

  const curFlow = useMemo(() => {
    return flows.find((f) => f.name === flowName) || flows[0];
  }, [flows, flowName]);

  const curNode = useMemo(() => {
    if (!curFlow) return undefined;
    return curFlow.nodes.find((n) => n.id === nodeId) || curFlow.nodes[0];
  }, [curFlow, nodeId]);

  const effectiveFlowName = curFlow ? curFlow.name : '';
  const effectiveNodeId = curNode ? curNode.id : '';

  const shownParams = useMemo(() => {
    if (!curNode) return [];
    return curNode.params.filter((p) => showAll || p.common);
  }, [curNode, showAll]);

  const dirtyValues = useMemo(() => {
    if (!curNode) return {};
    const out: Record<string, unknown> = {};
    for (const p of shownParams) {
      if (!(p.key in draft)) continue;
      const raw = draft[p.key];
      const origStr = typeof p.value === 'boolean' ? String(p.value) : String(p.value ?? '');
      if (raw === origStr) continue;
      if (p.type === 'boolean') {
        out[p.key] = raw === 'true';
      } else if (NUMERIC_TYPES.includes(p.type) || raw !== '' && !Number.isNaN(Number(raw)) && /^-?\d+(\.\d+)?$/.test(raw)) {
        const n = Number(raw);
        out[p.key] = n;
      } else {
        out[p.key] = raw;
      }
    }
    return out;
  }, [curNode, draft, shownParams]);

  const dirtyCount = Object.keys(dirtyValues).length;

  const setField = (key: string, val: string) => {
    setDraft((d) => ({...d, [key]: val}));
  };

  const apply = () => {
    if (!effectiveNodeId || dirtyCount === 0) return;
    wsBridge.sendCmd({type: 'set_params', nodeId: effectiveNodeId, values: dirtyValues});
    setDraft({});
  };

  return (
    <div className="params-panel">
      <div className="params-selectors">
        <label>所属流程</label>
        <select value={effectiveFlowName} onChange={(e) => {
          setFlowName(e.target.value);
          setNodeId('');
          setDraft({});
        }}>
          {flows.map((f) => <option key={f.name} value={f.name}>{f.name}</option>)}
        </select>
        <label>选择节点</label>
        <select value={effectiveNodeId} onChange={(e) => {
          setNodeId(e.target.value);
          setDraft({});
        }}>
          {curFlow && curFlow.nodes.map((n) => (
            <option key={n.id} value={n.id}>{n.label}（{n.op}）</option>
          ))}
        </select>
      </div>

      <div className="params-toolbar">
        <label className="chk-label">
          <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} />
          含排版/颜色参数
        </label>
        <span className="param-count">{curNode ? `${shownParams.length} 项参数` : ''}</span>
      </div>

      <div className="params-list">
        {!loaded && <div className="empty-note">正在加载节点参数...</div>}
        {loaded && shownParams.length === 0 && <div className="empty-note">该节点无可配置参数</div>}
        {shownParams.map((p) => {
          const rawVal = p.key in draft ? draft[p.key] : String(p.value ?? '');
          const changed = p.key in dirtyValues;
          return (
            <div key={p.key} className={`param-row ${changed ? 'changed' : ''}`}>
              <div className="param-key" title={`${PARAM_LABELS[p.key] ? `${PARAM_LABELS[p.key]} · ` : ''}${p.key} (${p.type})`}>
                <span>{PARAM_LABELS[p.key] || p.key}</span>
                <em>{p.key} · {p.type}</em>
              </div>
              {p.type === 'boolean' ? (
                <select value={rawVal === 'true' || rawVal === 'True' ? 'true' : 'false'} onChange={(e) => setField(p.key, e.target.value)}>
                  <option value="true">开启 (true)</option>
                  <option value="false">关闭 (false)</option>
                </select>
              ) : p.key === 'method' ? (
                <select value={rawVal} onChange={(e) => setField(p.key, e.target.value)}>
                  {Array.from(new Set(['otsu', 'adaptive', 'manual', rawVal])).map((m) => (
                    <option key={m} value={m}>{METHOD_LABELS[m] || m}</option>
                  ))}
                </select>
              ) : (
                <input
                  type={NUMERIC_TYPES.includes(p.type) ? 'number' : 'text'}
                  step="any"
                  value={rawVal}
                  onChange={(e) => setField(p.key, e.target.value)}
                />
              )}
            </div>
          );
        })}
      </div>

      <div className="params-actions">
        <button className="btn-plain active" disabled={dirtyCount === 0} onClick={apply}>
          应用修改{dirtyCount ? ` (${dirtyCount})` : ''}
        </button>
        <button
          className="btn-plain"
          disabled={!effectiveNodeId}
          onClick={() => {
            setDraft({});
            wsBridge.sendCmd({type: 'reset_params', nodeId: effectiveNodeId});
          }}
        >
          恢复默认
        </button>
      </div>
      <div className="hint">参数写入运行引擎后立即生效，无需重启流程；也可在对话框里说“把二值化阈值调成 120 的参数面板”。</div>
    </div>
  );
}
