import React, {useEffect, useRef, useState} from 'react';
import {MessageProcessor} from '@a2ui/web_core';
import {A2uiSurface, MarkdownComponentContext, ReactCatalogComponent} from '@a2ui/react';
import {injectBasicCatalogStyles} from '@a2ui/web_core/catalogs/basic/v1';
import {visionCatalog} from './catalog/visionCatalog';
import {wsBridge, IncomingEnvelope} from './ws/bridge';
import ParamsPanel from './components/ParamsPanel';
import {apiGet, uploadRecipe} from './api/client';

const SimpleMarkdown = ({markdown}: {markdown: string}) => <span style={{whiteSpace: 'pre-wrap'}}>{markdown}</span>;

const WELCOME_TEXT = '视觉检测引擎已就绪。您可以用自然语言描述想展示的节点图像、指标或参数面板（例如“只看外圆面的二值化原图、缺陷数趋势和阈值参数面板”），也可以在画布上自由拖动、缩放任意卡片。编排满意后点击右上角「发版 · 进入实时监控」。';
const welcomeMessage = (): ChatMsg => ({role: 'bot', text: WELCOME_TEXT});

interface ChatMsg {
  role: 'user' | 'bot' | 'error';
  text: string;
  chatId?: string;
  streaming?: boolean;
}

interface ManifestNode {
  label: string;
  operator: string;
  parameters: Record<string, unknown>;
}

interface ManifestFlow {
  name: string;
  nodes: ManifestNode[];
}

export default function App() {
  const [connected, setConnected] = useState(false);
  const [autoRunOn, setAutoRunOn] = useState(false);
  const [monitoring, setMonitoring] = useState(false);
  const [sideCollapsed, setSideCollapsed] = useState(false);
  const [projectName, setProjectName] = useState('默认方案');
  const [projectFlows, setProjectFlows] = useState<string[]>([]);
  const [manifestFlows, setManifestFlows] = useState<ManifestFlow[]>([]);
  const [sideTab, setSideTab] = useState<'chat' | 'params'>('chat');
  const [paramsRefreshKey, setParamsRefreshKey] = useState(0);
  const [uploading, setUploading] = useState(false);
  const [toast, setToast] = useState('');
  const [thinking, setThinking] = useState(false);
  const [thinkSecs, setThinkSecs] = useState(0);
  const [lastSync, setLastSync] = useState('');
  const lastMsgAtRef = useRef<number>(Date.now());
  const [input, setInput] = useState('');
  const [chat, setChat] = useState<ChatMsg[]>([welcomeMessage()]);
  const [errors, setErrors] = useState<string[]>([]);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const chatLogRef = useRef<HTMLDivElement | null>(null);
  const toastTimerRef = useRef<number | undefined>(undefined);

  const showToast = (text: string) => {
    setToast(text);
    if (toastTimerRef.current !== undefined) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => setToast(''), 4500);
  };

  const loadManifest = async () => {
    try {
      const j = await apiGet<{flows?: ManifestFlow[]}>('/api/manifest');
      if (Array.isArray(j.flows)) setManifestFlows(j.flows);
    } catch (e) {
      console.error('load manifest failed', e);
    }
  };

  const [processor] = useState(() => {
    const p = new MessageProcessor<ReactCatalogComponent>(
      [visionCatalog] as any,
      (action: any) => {
        wsBridge.sendCmd({type: 'action', action});
      },
      {
        version: '1.0',
        reportErrorsOnly: true,
        errorHandler: (err) => {
          const text = JSON.stringify(err);
          console.error('A2UI processor error', err);
          setErrors((prev) => [...prev.slice(-4), text]);
        },
      },
    );
    return p;
  });
  const [surfaces, setSurfaces] = useState(() => Array.from(processor.model.surfacesMap.values()));

  useEffect(() => {
    injectBasicCatalogStyles();
    loadManifest();
    const sync = () => setSurfaces(Array.from(processor.model.surfacesMap.values()));
    const s1 = processor.onSurfaceCreated(sync);
    const s2 = processor.onSurfaceDeleted(sync);

    const unsub = wsBridge.subscribe((env: IncomingEnvelope) => {
      if (env.type === 'a2ui') {
        lastMsgAtRef.current = Date.now();
        try {
          processor.processMessages(env.messages as any);
          setSurfaces(Array.from(processor.model.surfacesMap.values()));
        } catch (e) {
          console.error('Failed processing A2UI batch', e);
          setErrors((prev) => [...prev.slice(-4), String(e)]);
        }
      } else if (env.type === 'chat_delta') {
        setChat((prev) => {
          const idx = prev.findIndex((m) => m.chatId === env.chatId);
          if (idx === -1) {
            return [...prev.slice(-100), {role: 'bot', text: env.delta, chatId: env.chatId, streaming: true}];
          }
          const next = prev.slice();
          next[idx] = {...next[idx], text: next[idx].text + env.delta, streaming: true};
          return next;
        });
      } else if (env.type === 'chat_done') {
        setThinking(false);
        setChat((prev) => prev.map((m) => m.chatId === env.chatId
          ? {...m, text: env.text || m.text, streaming: false, role: env.error ? 'error' : 'bot'}
          : m));
      } else if (env.type === 'chat_history') {
        setThinking(false);
        const restored: ChatMsg[] = (env.messages || []).map((m) => ({
          role: m.role,
          text: m.text,
          chatId: m.chatId,
          streaming: false,
        }));
        setChat([welcomeMessage(), ...restored]);
      } else if (env.type === 'chat_reply') {
        setThinking(false);
        setChat((prev) => {
          const openIdx = prev.findIndex((m) => m.streaming);
          if (openIdx !== -1 && !prev[openIdx].text) {
            const next = prev.slice();
            next[openIdx] = {...next[openIdx], text: env.text, streaming: false};
            return next;
          }
          return [...prev.slice(-100), {role: 'bot', text: env.text}];
        });
      } else if (env.type === 'monitor_state') {
        setMonitoring(env.enabled);
      } else if (env.type === 'project_info') {
        setProjectName(env.name);
        setProjectFlows(env.flows);
        setParamsRefreshKey((k) => k + 1);
        loadManifest();
      } else if (env.type === 'toast') {
        showToast(env.text);
      } else if (env.type === 'error') {
        setThinking(false);
        setChat((prev) => prev.map((m) => (m.streaming ? {...m, streaming: false} : m)));
        setErrors((prev) => [...prev.slice(-4), env.message]);
      }
    });
    wsBridge.onStatusChange = (ok) => setConnected(ok);
    wsBridge.connect();
    return () => {
      s1.unsubscribe();
      s2.unsubscribe();
      unsub();
    };
  }, [processor]);

  useEffect(() => {
    if (chatLogRef.current) {
      chatLogRef.current.scrollTop = chatLogRef.current.scrollHeight;
    }
  }, [chat, thinking, sideTab]);

  useEffect(() => {
    if (!thinking) {
      setThinkSecs(0);
      return;
    }
    const started = Date.now();
    setThinkSecs(0);
    const timer = window.setInterval(() => {
      setThinkSecs(Math.floor((Date.now() - started) / 1000));
    }, 500);
    return () => window.clearInterval(timer);
  }, [thinking]);

  useEffect(() => {
    if (!monitoring) return;
    const updateClock = () => {
      const d = new Date(lastMsgAtRef.current);
      const pad = (n: number) => String(n).padStart(2, '0');
      setLastSync(`${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`);
    };
    updateClock();
    const timer = window.setInterval(updateClock, 1000);
    return () => window.clearInterval(timer);
  }, [monitoring]);

  const sendText = (text: string) => {
    const t = text.trim();
    if (!t || thinking) return;
    const chatId = 'c' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    setChat((prev) => [
      ...prev.slice(-100),
      {role: 'user', text: t},
      {role: 'bot', text: '', chatId, streaming: true},
    ]);
    wsBridge.sendCmd({type: 'chat', text: t, chatId});
    setThinking(true);
    setInput('');
  };

  const sendChat = () => sendText(input);

  const applyTemplate = (kind: 'station' | 'compare') => {
    const flows = manifestFlows.length ? manifestFlows : [];
    if (kind === 'station') {
      const f = flows[0] || {name: projectFlows[0] || '外圆面', nodes: [] as ManifestNode[]};
      const gray = f.nodes.find((n) => n.operator === 'indusmind.to-gray');
      const bin = f.nodes.find((n) => n.operator === 'indusmind.binarization');
      const disp = f.nodes.find((n) => n.operator === 'indusmind.region-display');
      const widgets: Record<string, unknown>[] = [
        {type: 'flowControls', flows: [f.name], showTcp: true, span: 12},
      ];
      if (gray) widgets.push({type: 'image', flow: f.name, node: gray.label, title: `${f.name} · 灰度图`, span: 4});
      if (bin) widgets.push({type: 'image', flow: f.name, node: bin.label, title: `${f.name} · 二值化中间产物`, span: 4});
      if (disp) widgets.push({type: 'image', flow: f.name, node: disp.label, title: `${f.name} · 区域显示叠加`, span: 4});
      if (bin) {
        const keys = Object.keys(bin.parameters || {}).filter((k) => !['font_size', 'opacity'].includes(k)).slice(0, 4);
        widgets.push({type: 'paramPanel', flow: f.name, node: bin.label, params: keys, span: 4});
      }
      if (disp) widgets.push({type: 'trend', metric: 'regionCount', flow: f.name, node: disp.label, title: `${f.name} · 缺陷数趋势`, unit: '个', span: 8});
      const intent = {surfaceId: 'vision-main', title: `${f.name} · 中间产物与参数调试`, widgets};
      wsBridge.sendCmd({type: 'set_intent', intent});
      setChat((c) => [...c, {role: 'user', text: '[看板模板] 单工位中间产物调试'}, {role: 'bot', text: `已应用单工位调试布局（基于流程 ${f.name}）。可在画布上自由拖动卡片、拉伸边缘微调尺寸。`}]);
    } else {
      const stFlows = flows.filter((f) => f.nodes.some((n) => n.operator === 'indusmind.region-display')).slice(0, 3);
      const targets = stFlows.length ? stFlows : flows.slice(0, 3);
      const widgets: Record<string, unknown>[] = [
        {type: 'flowControls', flows: targets.map((f) => f.name), showTcp: true, span: 12},
      ];
      for (const f of targets) {
        const bin = f.nodes.find((n) => n.operator === 'indusmind.binarization') || f.nodes[0];
        if (bin) widgets.push({type: 'image', flow: f.name, node: bin.label, title: `${f.name} · 二值化对比`, span: 4});
      }
      widgets.push({type: 'metric', source: 'global', name: 'ProductRate', label: '合格率', unit: '%', decimals: 1, span: 6});
      widgets.push({type: 'metric', source: 'global', name: 'ProductNG', label: '累计 NG', unit: '件', decimals: 0, span: 6});
      wsBridge.sendCmd({type: 'set_intent', intent: {surfaceId: 'vision-main', title: '多工位二值化对比看板', widgets}});
      setChat((c) => [...c, {role: 'user', text: '[看板模板] 多工位二值化对比'}, {role: 'bot', text: '已应用多工位对比布局，可自由拖动调整卡片位置与大小。'}]);
    }
  };

  const uploadFile = async (file: File) => {
    if (!file) return;
    if (!file.name.toLowerCase().endsWith('.improject')) {
      showToast('请选择 .improject 方案文件');
      return;
    }
    setUploading(true);
    showToast(`正在上传并解析方案：${file.name} ...`);
    try {
      const j = await uploadRecipe(file);
      if (j.ok) {
        setMonitoring(false);
        setAutoRunOn(false);
        setProjectName(j.name || file.name);
        setProjectFlows(j.flows || []);
        setParamsRefreshKey((k) => k + 1);
        showToast(`导入成功：${j.flowCount} 条流程、${j.nodeCount} 个节点，已切换运行引擎`);
        setChat((c) => [...c, {role: 'bot', text: `已导入新方案《${j.name}》并加载默认看板。可用自然语言重新编排，或在「节点参数」页调整节点参数。`}]);
      } else {
        showToast(`导入失败：${j.error || '未知错误'}`);
      }
    } catch (e) {
      showToast('上传请求失败: ' + String(e));
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const toggleMonitor = (enabled: boolean) => {
    setMonitoring(enabled);
    wsBridge.sendCmd({type: 'publish_monitor', enabled});
    if (enabled) showToast('已发版进入实时监控模式，已全屏自适应当前显示器');
  };

  useEffect(() => {
    if (!monitoring) return;
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape' && !document.fullscreenElement) toggleMonitor(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [monitoring]);

  const toggleFullscreen = () => {
    if (document.fullscreenElement) {
      document.exitFullscreen().catch(() => {});
    } else if (document.documentElement.requestFullscreen) {
      document.documentElement.requestFullscreen().catch(() => showToast('当前浏览器环境未允许进入系统全屏'));
    }
  };

  const runAllFlows = () => {
    const names = projectFlows.length ? projectFlows : ['焊接面', '皇冠面', '外圆面'];
    names.forEach((n) => wsBridge.sendCmd({type: 'run_flow', flowRef: n}));
  };

  const sampleFlow = manifestFlows.find((f) => f.nodes.some((n) => n.operator === 'indusmind.binarization'));
  const sampleFlowName = sampleFlow ? sampleFlow.name : (projectFlows[0] || '焊接面');

  return (
    <div className={`app-shell ${monitoring ? 'monitor-mode' : 'edit-mode'}`}>
      <div className="topbar">
        <div className="topbar-left">
          <div className="brand-lockup">
            <div className="brand-logo">
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#7dd3fc" strokeWidth="1.8" strokeLinecap="round">
                <circle cx="12" cy="12" r="9" />
                <circle cx="12" cy="12" r="3.2" />
                <path d="M12 3v5.8M19.8 7.5l-5 2.9M19.8 16.5l-5-2.9M12 21v-5.8M4.2 16.5l5-2.9M4.2 7.5l5 2.9" />
              </svg>
            </div>
            <div className="brand-text">
              <span className="brand-name">Indus<em>Mind</em></span>
              <span className="brand-sub">视觉检测平台</span>
            </div>
          </div>
          <span className={`badge-conn ${connected ? 'on' : 'off'}`}>{connected ? '已连接' : '连接中'}</span>
          <span className="recipe-tag" title={`当前方案：${projectName}`}>方案 · {projectName}</span>
          {monitoring && <span className="badge-monitor">实时监控模式</span>}
        </div>
        <div className="topbar-actions">
          {!monitoring && (
            <>
              <input
                ref={fileInputRef}
                type="file"
                accept=".improject"
                style={{display: 'none'}}
                onChange={(e) => {
                  const f = e.target.files && e.target.files[0];
                  if (f) uploadFile(f);
                }}
              />
              <button className="btn-plain" disabled={uploading} onClick={() => fileInputRef.current && fileInputRef.current.click()}>
                {uploading ? '正在导入...' : '导入方案'}
              </button>
              <button className="btn-plain" onClick={() => wsBridge.sendCmd({type: 'reset_layout'})}>
                恢复默认布局
              </button>
            </>
          )}
          <button
            className={`btn-plain ${autoRunOn ? 'active' : ''}`}
            onClick={() => {
              const next = !autoRunOn;
              setAutoRunOn(next);
              wsBridge.sendCmd({type: 'set_auto_run', enabled: next, interval: 3.0});
            }}
          >
            {autoRunOn ? '停止自动运行' : '自动运行'}
          </button>
          <button className="btn-plain" onClick={runAllFlows}>运行全部流程</button>
          {!monitoring && (
            <button className="btn-plain" onClick={() => setSideCollapsed((v) => !v)} title="收起/展开右侧面板">
              {sideCollapsed ? '展开面板' : '收起面板'}
            </button>
          )}
          {monitoring ? (
            <button className="btn-publish" onClick={() => toggleMonitor(false)}>返回编辑编排</button>
          ) : (
            <button className="btn-publish" onClick={() => toggleMonitor(true)}>发版 · 进入实时监控</button>
          )}
        </div>
      </div>

      {toast && <div className="toast-bar" onClick={() => setToast('')}>{toast}</div>}

      <div className="layout-wrap">
        <div className="main-stage">
          {errors.length > 0 && (
            <div className="err-banner">
              {errors.map((e, i) => <div key={i}>{e}</div>)}
              <button className="mini-btn" onClick={() => setErrors([])}>关闭提示</button>
            </div>
          )}
          <MarkdownComponentContext.Provider value={SimpleMarkdown}>
            {surfaces.length === 0 ? (
              <div style={{padding: 60, textAlign: 'center', color: '#64748b'}}>等待后端推送 A2UI Surface...</div>
            ) : (
              surfaces.map((s) => <A2uiSurface key={s.id} surface={s} />)
            )}
          </MarkdownComponentContext.Provider>
        </div>

        {!monitoring && !sideCollapsed && (
          <div className="side-panel">
            <div className="side-tabs">
              <button className={`side-tab ${sideTab === 'chat' ? 'active' : ''}`} onClick={() => setSideTab('chat')}>对话编排</button>
              <button className={`side-tab ${sideTab === 'params' ? 'active' : ''}`} onClick={() => setSideTab('params')}>节点参数</button>
              {sideTab === 'chat' && (
                <button
                  type="button"
                  className="chat-clear-btn"
                  title="清空对话记录"
                  onClick={() => wsBridge.sendCmd({type: 'clear_chat'})}
                >清空</button>
              )}
            </div>

            {sideTab === 'chat' ? (
              <div className="chat-pane">
                <div className="chat-log" ref={chatLogRef}>
                  {chat.map((m, i) => (
                    <div key={i} className={`chat-item ${m.role}`}>
                      {m.streaming && !m.text ? (
                        <span className="chat-thinking-inline">
                          <span className="think-dots"><i /><i /><i /></span>
                          <span>正在理解需求并编排布局</span>
                          <span style={{fontFamily: 'Consolas, monospace', fontSize: 11, color: '#38bdf8'}}>{thinkSecs}s</span>
                        </span>
                      ) : (
                        <>
                          {m.text}
                          {m.streaming && <span className="stream-cursor">▍</span>}
                        </>
                      )}
                    </div>
                  ))}
                </div>
                <div className="chips-box">
                  <div className="chips-title">快捷指令</div>
                  <div className="chips-row">
                    <button className="chip" disabled={thinking} onClick={() => sendText(`只看${sampleFlowName}的原图、二值化图和缺陷数趋势，其他不要`)}>{sampleFlowName}二值化+缺陷趋势</button>
                    <button className="chip" disabled={thinking} onClick={() => sendText('重新设计一个简洁监控大屏：包含各工位图像、总合格率指标卡、趋势图和通信日志')}>简洁监控大屏</button>
                  </div>
                  <div className="chips-title">看板模板</div>
                  <div className="chips-row">
                    <button className="chip" disabled={thinking} onClick={() => applyTemplate('station')}>单工位中间产物</button>
                    <button className="chip" disabled={thinking} onClick={() => applyTemplate('compare')}>多工位二值化对比</button>
                  </div>
                </div>
                <div className="chat-input-row">
                  <textarea
                    className="chat-input"
                    rows={2}
                    placeholder="描述想看的节点输入/输出/中间产物，如：把连通域分析结果也显示出来..."
                    value={input}
                    onChange={(e) => setInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && !e.shiftKey) {
                        e.preventDefault();
                        sendChat();
                      }
                    }}
                  />
                  <button className="btn-plain active send-btn" disabled={thinking} onClick={sendChat}>发送</button>
                </div>
              </div>
            ) : (
              <ParamsPanel refreshKey={paramsRefreshKey} />
            )}
          </div>
        )}
      </div>
      {monitoring && (
        <div className="monitor-float-bar">
          <span className="mf-dot" />
          <span>{projectName}</span>
          <span className="mf-clock" title="最近一次引擎数据推送时间">同步 {lastSync}</span>
          <button className="mf-btn" onClick={toggleFullscreen}>全屏</button>
          <button className="mf-btn" onClick={() => toggleMonitor(false)} title="快捷键 Esc">返回编排</button>
        </div>
      )}
    </div>
  );
}
