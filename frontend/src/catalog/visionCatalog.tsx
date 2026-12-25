import React, {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {createPortal} from 'react-dom';
import {Catalog, createFunctionImplementation} from '@a2ui/web_core';
import {basicCatalog} from '@a2ui/web_core/catalogs/basic/v1';
import {CommonSchemas} from '@a2ui/web_core/v1_0';
import {createComponentImplementation} from '@a2ui/react';
import {z} from 'zod';
import {wsBridge} from '../ws/bridge';

export const VISION_CATALOG_ID = 'https://example.com/catalogs/indusmind-vision/v1.json';
const BOARD_W = 1600;
const BOARD_H = 900;
const GRID = 20;
const SNAP_TOL = 8;
const MONO = 'Consolas, "JetBrains Mono", "SFMono-Regular", monospace';

let uidSeq = 100;

let headerToolSlot: HTMLDivElement | null = null;
const HEADER_TOOL_SLOT_EVT = 'indusmind:header-tool-slot';

const VisionHeader = createComponentImplementation(
  {
    name: 'VisionHeader',
    schema: z.object({
      title: CommonSchemas.DynamicString,
      statusText: CommonSchemas.DynamicString.optional(),
      editMode: CommonSchemas.DynamicBoolean.optional(),
    }),
  },
  ({props}) => {
    if (props.editMode === false) return null;
    const setSlotRef = (el: HTMLDivElement | null) => {
      headerToolSlot = el;
      window.dispatchEvent(new Event(HEADER_TOOL_SLOT_EVT));
    };
    return (
      <div style={{
        flexShrink: 0, width: '100%', height: 50, borderRadius: 12,
        background: 'linear-gradient(135deg, rgba(17,28,48,0.96) 0%, rgba(12,21,38,0.96) 100%)',
        border: '1px solid #1f304b', padding: '0 14px',
        display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, overflow: 'hidden',
        boxShadow: '0 6px 24px rgba(2, 6, 23, 0.28), inset 0 1px 0 rgba(148,163,184,0.06)',
      }}>
        <div style={{display: 'flex', alignItems: 'center', gap: 11, minWidth: 0, flex: '1 1 auto', overflow: 'hidden'}}>
          <div style={{width: 4, height: 24, borderRadius: 3, flexShrink: 0, background: 'linear-gradient(180deg, #38bdf8, #0284c7)', boxShadow: '0 0 12px rgba(56,189,248,0.55)'}} />
          <span style={{fontSize: 16, fontWeight: 700, letterSpacing: 0.4, color: '#f1f5f9', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', minWidth: 0}}>
            {props.title || '视觉检测看板'}
          </span>
          <span className="vhdr-edit-tag" style={{
            fontSize: 11, color: '#7dd3fc', background: 'rgba(14,165,233,0.1)', border: '1px solid rgba(56,189,248,0.22)',
            borderRadius: 5, padding: '2px 7px', whiteSpace: 'nowrap', flexShrink: 0,
          }}>
            自由编排
          </span>
        </div>
        <div ref={setSlotRef} className="vhdr-tool-slot" style={{display: 'flex', alignItems: 'center', flexShrink: 1, minWidth: 0, maxWidth: '100%', overflowX: 'auto'}} />
      </div>
    );
  },
);

const VisionImageView = createComponentImplementation(
  {
    name: 'VisionImageView',
    schema: z.object({
      title: CommonSchemas.DynamicString,
      src: CommonSchemas.DynamicString,
      overlays: CommonSchemas.DynamicValue.optional(),
      okNg: CommonSchemas.DynamicBoolean.optional(),
      statusLabel: CommonSchemas.DynamicString.optional(),
    }),
  },
  ({props}) => {
    const [dims, setDims] = useState<{w: number; h: number}>({w: 1000, h: 1000});
    const [area, setArea] = useState<{w: number; h: number}>({w: 400, h: 300});
    const areaRef = useRef<HTMLDivElement | null>(null);
    useEffect(() => {
      const el = areaRef.current;
      if (!el || typeof ResizeObserver === 'undefined') return;
      const update = () => {
        const w = el.clientWidth, h = el.clientHeight;
        if (w > 4 && h > 4) setArea({w, h});
      };
      update();
      const ro = new ResizeObserver(update);
      ro.observe(el);
      return () => ro.disconnect();
    }, []);

    const overlays = Array.isArray(props.overlays) ? (props.overlays as OverlayRegion[]) : [];
    const ok = props.okNg !== false;
    const ratio = Math.min(area.w / Math.max(1, dims.w), area.h / Math.max(1, dims.h));
    const dw = Math.max(1, dims.w * ratio);
    const dh = Math.max(1, dims.h * ratio);

    const bracketBase: React.CSSProperties = {position: 'absolute', width: 13, height: 13, pointerEvents: 'none'};
    const bColor = 'rgba(56, 189, 248, 0.75)';

    return (
      <div style={{
        width: '100%', height: '100%', flex: '1 1 auto', minHeight: 0,
        background: 'linear-gradient(180deg, #0e1829 0%, #0a1220 100%)', borderRadius: 10, overflow: 'hidden',
        border: '1px solid #203049', boxShadow: 'inset 0 1px 0 rgba(148,163,184,0.05)',
        display: 'flex', flexDirection: 'column',
      }}>
        <div style={{padding: '7px 12px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', background: 'rgba(19,30,50,0.85)', borderBottom: '1px solid #1b2a42', flexShrink: 0, gap: 8}}>
          <div style={{display: 'flex', alignItems: 'center', gap: 8, minWidth: 0}}>
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#38bdf8" strokeWidth="2" strokeLinecap="round">
              <circle cx="12" cy="12" r="3" />
              <path d="M3 8V5a2 2 0 0 1 2-2h3M16 3h3a2 2 0 0 1 2 2v3M21 16v3a2 2 0 0 1-2 2h-3M8 21H5a2 2 0 0 1-2-2v-3" />
            </svg>
            <span style={{fontWeight: 600, color: '#e8eef7', fontSize: 12.5, letterSpacing: 0.2, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap'}}>{props.title || '视觉图像'}</span>
          </div>
          <span style={{
            fontSize: 11.5, fontWeight: 700, letterSpacing: 0.8, padding: '2px 9px', borderRadius: 5, marginLeft: 8, flexShrink: 0,
            display: 'inline-flex', alignItems: 'center', gap: 6,
            background: ok ? 'rgba(22,163,74,0.14)' : 'rgba(220,38,38,0.16)',
            border: `1px solid ${ok ? 'rgba(34,197,94,0.45)' : 'rgba(248,113,113,0.45)'}`,
            color: ok ? '#4ade80' : '#fca5a5',
            boxShadow: ok ? '0 0 12px rgba(34,197,94,0.12)' : '0 0 12px rgba(239,68,68,0.15)',
          }}>
            <span style={{width: 6, height: 6, borderRadius: '50%', background: ok ? '#4ade80' : '#f87171'}} />
            {ok ? 'OK' : 'NG'}
          </span>
        </div>
        <div ref={areaRef} style={{
          position: 'relative', flex: 1, minHeight: 0, width: '100%', background: '#04070d',
          display: 'flex', alignItems: 'center', justifyContent: 'center', overflow: 'hidden',
        }}>
          {props.src ? (
            <div style={{position: 'relative', width: dw, height: dh, boxShadow: '0 0 0 1px rgba(56,189,248,0.12)'}}>
              <img
                src={props.src}
                alt={props.title || 'frame'}
                onLoad={(e) => {
                  const el = e.currentTarget;
                  if (el.naturalWidth && el.naturalHeight) {
                    setDims({w: el.naturalWidth, h: el.naturalHeight});
                  }
                }}
                style={{width: dw, height: dh, objectFit: 'fill', display: 'block'}}
              />
              {overlays.length > 0 && (
                <svg
                  viewBox={`0 0 ${dims.w} ${dims.h}`}
                  width={dw}
                  height={dh}
                  preserveAspectRatio="none"
                  style={{position: 'absolute', left: 0, top: 0, width: dw, height: dh, pointerEvents: 'none'}}
                >
                  {overlays.map((ov, i) => {
                    const col = ov.color || '#38bdf8';
                    if (ov.bbox && ov.bbox.length === 4) {
                      const [x, y, w, h] = ov.bbox;
                      return <rect key={i} x={x} y={y} width={w} height={h} fill="none" stroke={col} strokeWidth={Math.max(2, dims.w / 450)} />;
                    }
                    return null;
                  })}
                  {overlays.map((ov, i) =>
                    ov.centroid ? (
                      <circle key={'c' + i} cx={ov.centroid[0]} cy={ov.centroid[1]} r={Math.max(4, dims.w / 320)} fill="none" stroke="#facc15" strokeWidth={Math.max(1.5, dims.w / 900)} />
                    ) : null
                  )}
                </svg>
              )}
              <span style={{...bracketBase, left: -2, top: -2, borderLeft: `2px solid ${bColor}`, borderTop: `2px solid ${bColor}`}} />
              <span style={{...bracketBase, right: -2, top: -2, borderRight: `2px solid ${bColor}`, borderTop: `2px solid ${bColor}`}} />
              <span style={{...bracketBase, left: -2, bottom: -2, borderLeft: `2px solid ${bColor}`, borderBottom: `2px solid ${bColor}`}} />
              <span style={{...bracketBase, right: -2, bottom: -2, borderRight: `2px solid ${bColor}`, borderBottom: `2px solid ${bColor}`}} />
            </div>
          ) : (
            <div style={{display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 8, color: '#475569', padding: 20, textAlign: 'center'}}>
              <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="#334155" strokeWidth="1.5" strokeLinecap="round">
                <rect x="3" y="3" width="18" height="18" rx="3" /><circle cx="12" cy="12" r="4" />
              </svg>
              <span style={{fontSize: 12.5}}>暂无图像 · 运行流程后自动刷新</span>
            </div>
          )}
        </div>
        <div style={{padding: '5px 12px', fontSize: 11.5, color: '#8ea0b8', background: 'rgba(12,20,34,0.92)', borderTop: '1px solid #162338', flexShrink: 0, fontFamily: MONO, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap'}}>
          {props.statusLabel || 'READY'}
        </div>
      </div>
    );
  },
);

interface OverlayRegion {
  bbox?: [number, number, number, number];
  rotatedRect?: number[][];
  centroid?: [number, number];
  color?: string;
}

const OkNgBadge = createComponentImplementation(
  {
    name: 'OkNgBadge',
    schema: z.object({
      label: CommonSchemas.DynamicString,
      ok: CommonSchemas.DynamicBoolean,
    }),
  },
  ({props}) => {
    const ok = !!props.ok;
    return (
      <div style={{
        width: '100%', height: '100%', minHeight: 0, borderRadius: 10, padding: '8px 18px',
        background: ok
          ? 'radial-gradient(circle at 85% 50%, rgba(34,197,94,0.32), transparent 65%), linear-gradient(135deg, #0f3d2e, #14532d)'
          : 'radial-gradient(circle at 85% 50%, rgba(239,68,68,0.35), transparent 65%), linear-gradient(135deg, #4c1519, #7f1d1d)',
        color: '#f8fafc', display: 'flex', alignItems: 'center', justifyContent: 'space-between',
        border: `1px solid ${ok ? 'rgba(34,197,94,0.55)' : 'rgba(248,113,113,0.55)'}`,
        boxShadow: `0 0 24px ${ok ? 'rgba(34,197,94,0.12)' : 'rgba(239,68,68,0.16)'}`, overflow: 'hidden',
      }}>
        <span style={{fontSize: 14, fontWeight: 600, letterSpacing: 0.3, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap'}}>{props.label}</span>
        <span style={{fontSize: 28, fontWeight: 800, letterSpacing: 1.5, marginLeft: 10, fontFamily: MONO, color: ok ? '#86efac' : '#fecaca'}}>{ok ? 'OK' : 'NG'}</span>
      </div>
    );
  },
);

const MetricCard = createComponentImplementation(
  {
    name: 'MetricCard',
    schema: z.object({
      title: CommonSchemas.DynamicString,
      value: CommonSchemas.DynamicValue,
      unit: CommonSchemas.DynamicString.optional(),
      decimals: z.number().optional(),
      sub: CommonSchemas.DynamicString.optional(),
    }),
  },
  ({props}) => {
    const raw = props.value;
    let text = String(raw ?? 0);
    if (typeof raw === 'number' && typeof props.decimals === 'number') {
      text = raw.toFixed(props.decimals);
    }
    return (
      <div style={{
        width: '100%', height: '100%', minHeight: 0, position: 'relative',
        background: 'radial-gradient(circle at 92% 18%, rgba(56,189,248,0.13), transparent 55%), linear-gradient(180deg, #111b2e 0%, #0d1626 100%)',
        border: '1px solid #22334f', borderRadius: 10, padding: '10px 20px',
        display: 'flex', flexDirection: 'column', justifyContent: 'center', overflow: 'hidden',
      }}>
        <div style={{position: 'absolute', left: 0, top: 14, bottom: 14, width: 3, borderRadius: '0 3px 3px 0', background: 'linear-gradient(180deg, #38bdf8, #2563eb)'}} />
        <div style={{color: '#94a3b8', fontSize: 12, fontWeight: 500, letterSpacing: 0.6, marginBottom: 6, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap'}}>{props.title}</div>
        <div style={{color: '#f0f9ff', fontSize: 34, fontWeight: 700, fontFamily: MONO, fontVariantNumeric: 'tabular-nums', lineHeight: 1.1, letterSpacing: -0.5, textShadow: '0 0 20px rgba(56,189,248,0.2)'}}>
          {text}
          <span style={{fontSize: 13, color: '#7dd3fc', marginLeft: 7, fontWeight: 500, fontFamily: '-apple-system, "Microsoft YaHei", sans-serif'}}>{props.unit || ''}</span>
        </div>
        {props.sub ? <div style={{fontSize: 11.5, color: '#64748b', marginTop: 6, fontFamily: MONO}}>{props.sub}</div> : null}
      </div>
    );
  },
);

const TrendChart = createComponentImplementation(
  {
    name: 'TrendChart',
    schema: z.object({
      title: CommonSchemas.DynamicString,
      points: CommonSchemas.DynamicValue.optional(),
      unit: CommonSchemas.DynamicString.optional(),
    }),
  },
  ({props}) => {
    const [box, setBox] = useState<{w: number; h: number}>({w: 460, h: 160});
    const wrapRef = useRef<HTMLDivElement | null>(null);
    const gidRef = useRef<string>('');
    if (!gidRef.current) {
      uidSeq += 1;
      gidRef.current = 'tgrad' + uidSeq;
    }

    useEffect(() => {
      const el = wrapRef.current;
      if (!el || typeof ResizeObserver === 'undefined') return;
      const update = () => {
        const w = el.clientWidth, h = el.clientHeight;
        if (w > 20 && h > 20) setBox({w, h});
      };
      update();
      const ro = new ResizeObserver(update);
      ro.observe(el);
      return () => ro.disconnect();
    }, []);

    const pts: number[] = Array.isArray(props.points)
      ? (props.points as unknown[]).map((v) => Number(v) || 0)
      : [];
    const W = box.w, H = box.h, padL = 44, padR = 18, padT = 14, padB = 24;
    const minV = pts.length ? Math.min(...pts, 0) : 0;
    const maxV = pts.length ? Math.max(...pts, 10) : 100;
    const span = maxV - minV || 1;
    const xOf = (i: number) => pts.length <= 1 ? padL + (W - padL - padR) / 2 : padL + (i * (W - padL - padR)) / (pts.length - 1);
    const yOf = (v: number) => padT + (1 - (v - minV) / span) * (H - padT - padB);
    const poly = pts.map((v, i) => `${xOf(i).toFixed(1)},${yOf(v).toFixed(1)}`).join(' ');
    const baseY = H - padB;
    const areaPath = pts.length > 1 ? `M ${xOf(0).toFixed(1)} ${baseY} L ${pts.map((v, i) => `${xOf(i).toFixed(1)} ${yOf(v).toFixed(1)}`).join(' L ')} L ${xOf(pts.length - 1).toFixed(1)} ${baseY} Z` : '';
    const last = pts.length ? pts[pts.length - 1] : 0;

    return (
      <div style={{
        width: '100%', height: '100%', minHeight: 0,
        background: 'linear-gradient(180deg, #0e1829 0%, #0a1220 100%)', border: '1px solid #203049',
        borderRadius: 10, padding: '10px 12px 8px', display: 'flex', flexDirection: 'column',
      }}>
        <div style={{display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6, flexShrink: 0, gap: 8}}>
          <span style={{fontSize: 12.5, color: '#dbe5f2', fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap'}}>{props.title}</span>
          <div style={{display: 'flex', alignItems: 'center', gap: 10, flexShrink: 0}}>
            {pts.length > 0 && (
              <span style={{fontSize: 11, color: '#64748b', fontFamily: MONO, fontVariantNumeric: 'tabular-nums'}}>
                MAX {Math.max(...pts).toFixed(0)}
              </span>
            )}
            <span style={{fontSize: 13, color: '#38bdf8', fontFamily: MONO, fontWeight: 700, fontVariantNumeric: 'tabular-nums'}}>
              {last.toFixed(2)}{props.unit || ''}
            </span>
          </div>
        </div>
        <div ref={wrapRef} style={{flex: 1, minHeight: 0, width: '100%'}}>
          <svg viewBox={`0 0 ${W} ${H}`} style={{width: '100%', height: '100%', display: 'block'}}>
            <defs>
              <linearGradient id={gidRef.current} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#38bdf8" stopOpacity="0.28" />
                <stop offset="100%" stopColor="#38bdf8" stopOpacity="0.0" />
              </linearGradient>
            </defs>
            {[0, 0.25, 0.5, 0.75, 1].map((f) => {
              const y = padT + f * (H - padT - padB);
              const val = maxV - f * span;
              return (
                <g key={f}>
                  <line x1={padL} y1={y} x2={W - padR} y2={y} stroke={f === 1 ? '#2b3d59' : '#18263c'} strokeDasharray={f === 1 ? undefined : '3 4'} />
                  <text x={padL - 8} y={y + 3.5} fill="#64748b" fontSize={10} textAnchor="end" fontFamily={MONO}>{val.toFixed(0)}</text>
                </g>
              );
            })}
            {pts.length > 1 && (
              <>
                <path d={areaPath} fill={`url(#${gidRef.current})`} />
                <polyline points={poly} fill="none" stroke="#38bdf8" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
              </>
            )}
            {pts.length > 1 && pts.map((v, i) => (
              <circle key={i} cx={xOf(i)} cy={yOf(v)} r={2.2} fill="#0b1220" stroke="#38bdf8" strokeWidth={1.4} />
            ))}
            {pts.length > 0 && (
              <>
                <circle cx={xOf(pts.length - 1)} cy={yOf(last)} r={8} fill="rgba(56,189,248,0.18)" />
                <circle cx={xOf(pts.length - 1)} cy={yOf(last)} r={3.6} fill="#38bdf8" stroke="#e0f2fe" strokeWidth={1.5} />
              </>
            )}
            {pts.length === 0 && <text x={W / 2} y={H / 2} fill="#64748b" fontSize={12} textAnchor="middle">累计运行样本后自动生成趋势曲线</text>}
          </svg>
        </div>
      </div>
    );
  },
);

const QueueTable = createComponentImplementation(
  {
    name: 'QueueTable',
    schema: z.object({
      title: CommonSchemas.DynamicString.optional(),
      columns: CommonSchemas.DynamicValue.optional(),
      rows: CommonSchemas.DynamicValue.optional(),
    }),
  },
  ({props}) => {
    const cols: string[] = Array.isArray(props.columns) ? (props.columns as string[]) : [];
    const rows: unknown[][] = Array.isArray(props.rows) ? (props.rows as unknown[][]) : [];
    return (
      <div style={{
        background: '#0c1524', border: '1px solid #203049', borderRadius: 10, overflow: 'hidden',
        width: '100%', height: '100%', minHeight: 0, display: 'flex', flexDirection: 'column',
      }}>
        {props.title ? (
          <div style={{padding: '7px 12px', fontSize: 12.5, fontWeight: 600, color: '#dbe5f2', background: '#132038', borderBottom: '1px solid #1b2a42', flexShrink: 0}}>{props.title}</div>
        ) : null}
        <div style={{flex: 1, minHeight: 0, overflow: 'auto'}}>
          <table style={{width: '100%', borderCollapse: 'collapse', fontSize: 12, fontVariantNumeric: 'tabular-nums'}}>
            <thead>
              <tr>
                {cols.map((c, i) => (
                  <th key={i} style={{position: 'sticky', top: 0, background: '#16243d', color: '#94a3b8', textAlign: 'left', padding: '6px 10px', fontWeight: 600, fontSize: 11.5, letterSpacing: 0.3, borderBottom: '1px solid #253654', zIndex: 1}}>
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, ri) => (
                <tr key={ri} style={{background: ri % 2 === 1 ? 'rgba(30,45,72,0.22)' : 'transparent', borderTop: '1px solid rgba(22,34,56,0.7)'}}>
                  {cols.map((_, ci) => {
                    const cell = String(r[ci] ?? '');
                    const isFalse = cell.includes(':false') || cell === 'false';
                    const isTrue = cell.includes(':true') || cell === 'true';
                    return (
                      <td key={ci} style={{
                        padding: '5px 10px',
                        color: isTrue ? '#4ade80' : isFalse ? '#f87171' : '#d3deec',
                        fontFamily: ci === 0 || isTrue || isFalse ? MONO : undefined, whiteSpace: 'nowrap',
                      }}>
                        {cell}
                      </td>
                    );
                  })}
                </tr>
              ))}
              {rows.length === 0 && (
                <tr><td colSpan={Math.max(1, cols.length)} style={{padding: 14, color: '#52627a', textAlign: 'center'}}>队列为空 · 等待触发</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    );
  },
);

const CommLogView = createComponentImplementation(
  {
    name: 'CommLogView',
    schema: z.object({
      title: CommonSchemas.DynamicString.optional(),
      logs: CommonSchemas.DynamicValue.optional(),
    }),
  },
  ({props}) => {
    const logs: string[] = Array.isArray(props.logs) ? (props.logs as string[]) : [];
    return (
      <div style={{
        background: '#070d18', border: '1px solid #1e2d46', borderRadius: 10, overflow: 'hidden',
        width: '100%', height: '100%', minHeight: 0, display: 'flex', flexDirection: 'column',
      }}>
        <div style={{padding: '7px 12px', fontSize: 12.5, fontWeight: 600, color: '#dbe5f2', background: '#101b2f', borderBottom: '1px solid #1a2840', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexShrink: 0}}>
          <span>{props.title || '通信日志'}</span>
          <span style={{fontSize: 10.5, color: '#64748b', fontFamily: MONO, fontWeight: 400}}>{logs.length} LINES</span>
        </div>
        <div style={{flex: 1, minHeight: 0, overflow: 'auto', padding: '7px 12px', fontFamily: MONO, fontSize: 11.5, lineHeight: 1.7, fontVariantNumeric: 'tabular-nums'}}>
          {logs.length === 0 ? <div style={{color: '#475569'}}>监听中 · 暂无 TCP 收发报文</div> : null}
          {logs.slice().reverse().map((line, i) => {
            const rxIdx = line.indexOf(' RX ');
            const txIdx = line.indexOf(' TX ');
            const tagIdx = rxIdx !== -1 ? rxIdx : txIdx;
            if (tagIdx !== -1) {
              const isRx = rxIdx !== -1;
              const tag = isRx ? 'RX' : 'TX';
              const before = line.slice(0, tagIdx);
              const rest = line.slice(tagIdx + 4);
              return (
                <div key={i} style={{display: 'flex', alignItems: 'baseline', gap: 8, whiteSpace: 'pre-wrap', wordBreak: 'break-all'}}>
                  <span style={{color: '#55657d', flexShrink: 0}}>{before.trim()}</span>
                  <span style={{
                    fontSize: 10, fontWeight: 700, padding: '0 5px', borderRadius: 4, flexShrink: 0,
                    background: isRx ? 'rgba(56,189,248,0.14)' : 'rgba(74,222,128,0.14)',
                    color: isRx ? '#38bdf8' : '#4ade80',
                    border: `1px solid ${isRx ? 'rgba(56,189,248,0.3)' : 'rgba(74,222,128,0.3)'}`,
                  }}>
                    {tag}
                  </span>
                  <span style={{color: isRx ? '#bae6fd' : '#d1fae5'}}>{rest}</span>
                </div>
              );
            }
            return <div key={i} style={{color: '#94a3b8', whiteSpace: 'pre-wrap'}}>{line}</div>;
          })}
        </div>
      </div>
    );
  },
);

const VisionPanel = createComponentImplementation(
  {
    name: 'VisionPanel',
    schema: z.object({
      children: z.array(z.string()),
      growIds: z.array(z.string()).optional(),
    }),
  },
  ({props, buildChild}) => {
    const growSet = new Set<string>(Array.isArray(props.growIds) ? props.growIds : []);
    const ids: string[] = Array.isArray(props.children) ? props.children : [];
    return (
      <div style={{
        width: '100%', height: '100%', minHeight: 0,
        background: 'linear-gradient(180deg, #111b2e 0%, #0d1626 100%)',
        border: '1px solid #22324b', borderRadius: 10, padding: 9,
        boxShadow: '0 6px 18px rgba(2,6,23,0.22), inset 0 1px 0 rgba(148,163,184,0.05)',
        display: 'flex', flexDirection: 'column', gap: 8, overflow: 'hidden',
      }}>
        {ids.map((cid) => {
          const grow = growSet.has(cid);
          return (
            <div
              key={cid}
              style={{
                flex: grow ? '1 1 auto' : '0 0 auto',
                minHeight: 0,
                display: 'flex',
                flexDirection: 'column',
                overflow: grow ? 'hidden' : 'visible',
              }}
            >
              {buildChild(cid)}
            </div>
          );
        })}
      </div>
    );
  },
);

interface BoardItem {
  id: string;
  index: number;
  type: string;
  x: number;
  y: number;
  w: number;
  h: number;
  z: number;
  title?: string;
}

interface GuideLine {
  orient: 'v' | 'h';
  pos: number;
}

interface CtxMenuState {
  x: number;
  y: number;
  index: number;
}

function normalizeBoardItems(raw: unknown): BoardItem[] {
  if (!Array.isArray(raw)) return [];
  const out: BoardItem[] = [];
  raw.forEach((r, i) => {
    if (!r || typeof r !== 'object') return;
    const o = r as Record<string, unknown>;
    const num = (k: string, d: number) => {
      const v = Number(o[k]);
      return Number.isFinite(v) ? v : d;
    };
    out.push({
      id: String(o.id ?? ''),
      index: num('index', i),
      type: String(o.type ?? ''),
      x: num('x', 24),
      y: num('y', 24 + i * 40),
      w: Math.max(160, num('w', 420)),
      h: Math.max(80, num('h', 300)),
      z: num('z', i + 1),
      title: o.title !== undefined ? String(o.title) : undefined,
    });
  });
  return out;
}

function cloneItems(list: BoardItem[]): BoardItem[] {
  return list.map((it) => ({...it}));
}

function clampNum(v: number, lo: number, hi: number) {
  return Math.max(lo, Math.min(hi, v));
}

function commitBoxes(list: BoardItem[]) {
  wsBridge.sendCmd({
    type: 'set_widget_boxes',
    boxes: list.map((it) => ({index: it.index, x: it.x, y: it.y, w: it.w, h: it.h, z: it.z})),
  });
}

function handleStyles(scale: number): Array<{dir: string; cursor: string; style: React.CSSProperties}> {
  const t = Math.max(8, 10 / Math.max(0.05, scale));
  const c = Math.max(16, 16 / Math.max(0.05, scale));
  return [
    {dir: 'n', cursor: 'ns-resize', style: {top: -t / 2, left: c, right: c, height: t}},
    {dir: 's', cursor: 'ns-resize', style: {bottom: -t / 2, left: c, right: c, height: t}},
    {dir: 'e', cursor: 'ew-resize', style: {right: -t / 2, top: c, bottom: c, width: t}},
    {dir: 'w', cursor: 'ew-resize', style: {left: -t / 2, top: c, bottom: c, width: t}},
    {dir: 'nw', cursor: 'nwse-resize', style: {top: -c * 0.4, left: -c * 0.4, width: c, height: c}},
    {dir: 'ne', cursor: 'nesw-resize', style: {top: -c * 0.4, right: -c * 0.4, width: c, height: c}},
    {dir: 'sw', cursor: 'nesw-resize', style: {bottom: -c * 0.4, left: -c * 0.4, width: c, height: c}},
    {dir: 'se', cursor: 'nwse-resize', style: {bottom: -c * 0.4, right: -c * 0.4, width: c, height: c}},
  ];
}

function NumBox({label, value, min, max, onCommit}: {label: string; value: number; min: number; max: number; onCommit: (v: number) => void}) {
  const [draft, setDraft] = useState(String(Math.round(value)));
  const focusedRef = useRef(false);
  useEffect(() => {
    if (!focusedRef.current) setDraft(String(Math.round(value)));
  }, [value]);
  const commit = () => {
    focusedRef.current = false;
    const n = Number(draft);
    if (draft.trim() !== '' && Number.isFinite(n)) {
      const v = Math.round(clampNum(n, min, max));
      onCommit(v);
      setDraft(String(v));
    } else {
      setDraft(String(Math.round(value)));
    }
  };
  return (
    <label className="num-box">
      <span>{label}</span>
      <input
        type="number"
        value={draft}
        min={min}
        max={max}
        onFocus={() => { focusedRef.current = true; }}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === 'Enter') {
            (e.currentTarget as HTMLInputElement).blur();
          }
        }}
      />
    </label>
  );
}

const INTERACTIVE_SELECTOR = 'button, input, select, textarea, label, a, a2ui-basic-button, a2ui-basic-textfield, .free-edit-bar, .rh';

const VisionBoard = createComponentImplementation(
  {
    name: 'VisionBoard',
    schema: z.object({
      children: z.array(z.string()).optional(),
      boardItems: CommonSchemas.DynamicValue.optional(),
      editMode: CommonSchemas.DynamicBoolean.optional(),
    }),
  },
  ({props, buildChild}) => {
    const edit = props.editMode !== false;
    const [items, setItems] = useState<BoardItem[]>(() => normalizeBoardItems(props.boardItems));
    const itemsRef = useRef<BoardItem[]>(items);
    const draggingRef = useRef(false);
    const scaleRef = useRef(1);
    const snapRef = useRef(true);
    const guidesOnRef = useRef(true);
    const [activeIndex, setActiveIndex] = useState<number | null>(null);
    const [snap, setSnap] = useState(true);
    const [guidesOn, setGuidesOn] = useState(true);
    const [guides, setGuides] = useState<GuideLine[]>([]);
    const [hud, setHud] = useState<{x: number; y: number; w: number; h: number} | null>(null);
    const [selected, setSelected] = useState<number[]>([]);
    const selectedRef = useRef<number[]>([]);
    const [undoStack, setUndoStack] = useState<BoardItem[][]>([]);
    const [redoStack, setRedoStack] = useState<BoardItem[][]>([]);
    const [zoomFactor, setZoomFactor] = useState(1);
    const [avail, setAvail] = useState({w: 1400, h: 760});
    const [ctxMenu, setCtxMenu] = useState<CtxMenuState | null>(null);
    const areaRef = useRef<HTMLDivElement | null>(null);
    const outerRef = useRef<HTMLDivElement | null>(null);
    const [outerH, setOuterH] = useState(700);
    const [toolSlot, setToolSlot] = useState<HTMLDivElement | null>(() => headerToolSlot);
    const nudgeSnapshotRef = useRef<BoardItem[] | null>(null);
    const nudgeTimerRef = useRef<number | undefined>(undefined);

    snapRef.current = snap;
    guidesOnRef.current = guidesOn;
    selectedRef.current = selected;

    const applyLocal = useCallback((next: BoardItem[]) => {
      itemsRef.current = next;
      setItems(next);
    }, []);

    useEffect(() => {
      if (!draggingRef.current) {
        const next = normalizeBoardItems(props.boardItems);
        applyLocal(next);
        setSelected((prev) => prev.filter((idx) => idx < next.length));
      }
    }, [props.boardItems, applyLocal]);

    useEffect(() => {
      if (!edit) {
        setUndoStack([]);
        setRedoStack([]);
        setSelected([]);
        setGuides([]);
        setHud(null);
        setCtxMenu(null);
      }
    }, [edit]);

    useEffect(() => {
      const syncSlot = () => setToolSlot(headerToolSlot);
      syncSlot();
      window.addEventListener(HEADER_TOOL_SLOT_EVT, syncSlot);
      return () => window.removeEventListener(HEADER_TOOL_SLOT_EVT, syncSlot);
    }, []);

    useEffect(() => {
      if (!ctxMenu) return;
      const close = () => setCtxMenu(null);
      const onKey = (ev: KeyboardEvent) => {
        if (ev.key === 'Escape') setCtxMenu(null);
      };
      window.addEventListener('pointerdown', close);
      window.addEventListener('blur', close);
      window.addEventListener('keydown', onKey);
      return () => {
        window.removeEventListener('pointerdown', close);
        window.removeEventListener('blur', close);
        window.removeEventListener('keydown', onKey);
      };
    }, [ctxMenu]);

    useEffect(() => {
      const outer = outerRef.current;
      const el = areaRef.current;
      if (!outer || !el) return;
      const measure = () => {
        if (!edit) {
          setOuterH(window.innerHeight);
          setAvail({w: window.innerWidth, h: window.innerHeight});
          return;
        }
        const or = outer.getBoundingClientRect();
        if (or.height > 10) {
          const nh = Math.max(300, window.innerHeight - or.top - 10);
          setOuterH(nh);
        }
        const r = el.getBoundingClientRect();
        const availW = r.width > 40 ? r.width : window.innerWidth - 40;
        const availH = Math.max(200, r.height > 40 ? r.height : window.innerHeight - r.top - 40);
        setAvail({w: availW, h: availH});
      };
      measure();
      const timer = window.setTimeout(measure, 150);
      window.addEventListener('resize', measure);
      let ro: ResizeObserver | undefined;
      if (typeof ResizeObserver !== 'undefined') {
        ro = new ResizeObserver(measure);
        ro.observe(el);
      }
      return () => {
        window.removeEventListener('resize', measure);
        window.clearTimeout(timer);
        if (ro) ro.disconnect();
      };
    }, [edit, outerH, selected.length > 0]);

    const baseScale = Math.min(avail.w / BOARD_W, avail.h / BOARD_H);
    const scale = Math.max(0.05, baseScale * zoomFactor);
    scaleRef.current = scale;
    const invScale = 1 / Math.max(0.05, scale);

    const pushUndo = (snapshot: BoardItem[]) => {
      setUndoStack((prev) => [...prev.slice(-39), cloneItems(snapshot)]);
      setRedoStack([]);
    };

    const undo = useCallback(() => {
      setUndoStack((prevUndo) => {
        if (!prevUndo.length) return prevUndo;
        const snapItems = prevUndo[prevUndo.length - 1];
        setRedoStack((prevRedo) => [...prevRedo.slice(-39), cloneItems(itemsRef.current)]);
        applyLocal(cloneItems(snapItems));
        commitBoxes(snapItems);
        return prevUndo.slice(0, -1);
      });
    }, [applyLocal]);

    const redo = useCallback(() => {
      setRedoStack((prevRedo) => {
        if (!prevRedo.length) return prevRedo;
        const snapItems = prevRedo[prevRedo.length - 1];
        setUndoStack((prevUndo) => [...prevUndo.slice(-39), cloneItems(itemsRef.current)]);
        applyLocal(cloneItems(snapItems));
        commitBoxes(snapItems);
        return prevRedo.slice(0, -1);
      });
    }, [applyLocal]);

    const removeIndices = (indices: number[]) => {
      const uniq = Array.from(new Set(indices)).sort((a, b) => a - b);
      if (!uniq.length) return;
      if (uniq.length === 1) {
        wsBridge.sendCmd({type: 'edit_widget', action: 'remove', index: uniq[0]});
      } else {
        wsBridge.sendCmd({type: 'edit_widget', action: 'remove_many', indices: uniq});
      }
      setSelected([]);
    };

    const alignSelected = (kind: 'left' | 'right' | 'top' | 'bottom' | 'hdist' | 'vdist') => {
      const selSet = new Set(selectedRef.current);
      const sel = itemsRef.current.filter((p) => selSet.has(p.index));
      if (sel.length < 2) return;
      const map = new Map<number, {x: number; y: number}>();
      const minX = Math.min(...sel.map((p) => p.x));
      const maxRight = Math.max(...sel.map((p) => p.x + p.w));
      const minY = Math.min(...sel.map((p) => p.y));
      const maxBottom = Math.max(...sel.map((p) => p.y + p.h));
      if (kind === 'left') sel.forEach((p) => map.set(p.index, {x: minX, y: p.y}));
      if (kind === 'right') sel.forEach((p) => map.set(p.index, {x: maxRight - p.w, y: p.y}));
      if (kind === 'top') sel.forEach((p) => map.set(p.index, {x: p.x, y: minY}));
      if (kind === 'bottom') sel.forEach((p) => map.set(p.index, {x: p.x, y: maxBottom - p.h}));
      if (kind === 'hdist' && sel.length >= 3) {
        const ordered = sel.slice().sort((a, b) => a.x - b.x);
        const totalW = ordered.reduce((acc, p) => acc + p.w, 0);
        const gap = Math.max(0, (maxRight - minX - totalW) / (ordered.length - 1));
        let curX = minX;
        ordered.forEach((p) => {
          map.set(p.index, {x: Math.round(curX), y: p.y});
          curX += p.w + gap;
        });
      }
      if (kind === 'vdist' && sel.length >= 3) {
        const ordered = sel.slice().sort((a, b) => a.y - b.y);
        const totalH = ordered.reduce((acc, p) => acc + p.h, 0);
        const gap = Math.max(0, (maxBottom - minY - totalH) / (ordered.length - 1));
        let curY = minY;
        ordered.forEach((p) => {
          map.set(p.index, {x: p.x, y: Math.round(curY)});
          curY += p.h + gap;
        });
      }
      pushUndo(itemsRef.current);
      const next = itemsRef.current.map((p) => {
        const pos = map.get(p.index);
        if (!pos) return p;
        return {...p, x: clampNum(pos.x, 0, BOARD_W - p.w), y: clampNum(pos.y, 0, BOARD_H - p.h)};
      });
      applyLocal(next);
      commitBoxes(next);
    };

    const applySingleBox = (field: 'x' | 'y' | 'w' | 'h', val: number) => {
      if (selected.length !== 1) return;
      const idx = selected[0];
      pushUndo(itemsRef.current);
      const next = itemsRef.current.map((p) => {
        if (p.index !== idx) return p;
        let {x, y, w, h} = p;
        if (field === 'w') w = clampNum(val, 160, BOARD_W);
        else if (field === 'h') h = clampNum(val, 80, BOARD_H);
        else if (field === 'x') x = clampNum(val, 0, BOARD_W - w);
        else if (field === 'y') y = clampNum(val, 0, BOARD_H - h);
        x = clampNum(x, 0, BOARD_W - w);
        y = clampNum(y, 0, BOARD_H - h);
        return {...p, x, y, w, h};
      });
      applyLocal(next);
      commitBoxes(next);
    };

    useEffect(() => {
      if (!edit) return;
      const onKey = (ev: KeyboardEvent) => {
        const t = ev.target as HTMLElement | null;
        if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)) return;
        const mod = ev.ctrlKey || ev.metaKey;
        const key = ev.key.toLowerCase();
        if (mod && key === 'z') {
          ev.preventDefault();
          if (ev.shiftKey) redo(); else undo();
          return;
        }
        if (mod && key === 'y') {
          ev.preventDefault();
          redo();
          return;
        }
        const sel = selectedRef.current;
        if ((ev.key === 'Delete' || ev.key === 'Backspace') && sel.length) {
          ev.preventDefault();
          removeIndices(sel);
          return;
        }
        const arrows: Record<string, [number, number]> = {
          ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1],
        };
        if (ev.key in arrows && sel.length) {
          ev.preventDefault();
          if (!nudgeSnapshotRef.current) nudgeSnapshotRef.current = cloneItems(itemsRef.current);
          const step = ev.shiftKey ? GRID : 1;
          const [ux, uy] = arrows[ev.key];
          const selSet = new Set(sel);
          const next = itemsRef.current.map((p) => selSet.has(p.index)
            ? {...p, x: clampNum(p.x + ux * step, 0, BOARD_W - p.w), y: clampNum(p.y + uy * step, 0, BOARD_H - p.h)}
            : p);
          applyLocal(next);
          if (nudgeTimerRef.current !== undefined) window.clearTimeout(nudgeTimerRef.current);
          nudgeTimerRef.current = window.setTimeout(() => {
            if (nudgeSnapshotRef.current) {
              pushUndo(nudgeSnapshotRef.current);
              commitBoxes(itemsRef.current);
              nudgeSnapshotRef.current = null;
            }
          }, 280);
        }
      };
      window.addEventListener('keydown', onKey);
      return () => window.removeEventListener('keydown', onKey);
    });

    const computeSnap = (
      edges: {left?: number; right?: number; centerX?: number; top?: number; bottom?: number; centerY?: number},
      excludeIndices: Set<number>,
      enabled: boolean,
    ): {dx: number; dy: number; lines: GuideLine[]} => {
      if (!enabled || !guidesOnRef.current) return {dx: 0, dy: 0, lines: []};
      const vGuides = [0, BOARD_W / 2, BOARD_W, 24, BOARD_W - 24];
      const hGuides = [0, BOARD_H / 2, BOARD_H, 24, BOARD_H - 24];
      itemsRef.current.forEach((o) => {
        if (excludeIndices.has(o.index)) return;
        vGuides.push(o.x, o.x + o.w / 2, o.x + o.w);
        hGuides.push(o.y, o.y + o.h / 2, o.y + o.h);
      });
      let bestDx: number | null = null;
      let vLine: number | null = null;
      const xs = [edges.left, edges.centerX, edges.right].filter((v): v is number => v !== undefined);
      xs.forEach((val) => {
        vGuides.forEach((g) => {
          const d = g - val;
          if (Math.abs(d) <= SNAP_TOL && (bestDx === null || Math.abs(d) < Math.abs(bestDx))) {
            bestDx = d;
            vLine = g;
          }
        });
      });
      let bestDy: number | null = null;
      let hLine: number | null = null;
      const ys = [edges.top, edges.centerY, edges.bottom].filter((v): v is number => v !== undefined);
      ys.forEach((val) => {
        hGuides.forEach((g) => {
          const d = g - val;
          if (Math.abs(d) <= SNAP_TOL && (bestDy === null || Math.abs(d) < Math.abs(bestDy))) {
            bestDy = d;
            hLine = g;
          }
        });
      });
      const lines: GuideLine[] = [];
      if (vLine !== null) lines.push({orient: 'v', pos: vLine});
      if (hLine !== null) lines.push({orient: 'h', pos: hLine});
      return {dx: bestDx !== null ? bestDx : 0, dy: bestDy !== null ? bestDy : 0, lines};
    };

    const startPointer = (e: React.PointerEvent, it: BoardItem, mode: string) => {
      if (e.button !== 0) return;
      e.preventDefault();
      e.stopPropagation();

      let currentSelected = selectedRef.current.slice();
      if (mode === 'move') {
        if (e.ctrlKey || e.metaKey) {
          currentSelected = currentSelected.includes(it.index)
            ? currentSelected.filter((idx) => idx !== it.index)
            : currentSelected.concat(it.index);
          setSelected(currentSelected);
          return;
        }
        if (!currentSelected.includes(it.index)) {
          currentSelected = [it.index];
          setSelected(currentSelected);
        }
      }

      const startX = e.clientX;
      const startY = e.clientY;
      const orig = {x: it.x, y: it.y, w: it.w, h: it.h};
      const groupIndices = new Set<number>(mode === 'move' ? currentSelected : [it.index]);
      const groupOrig = new Map<number, {x: number; y: number}>();
      itemsRef.current.forEach((p) => {
        if (groupIndices.has(p.index)) groupOrig.set(p.index, {x: p.x, y: p.y});
      });
      const snapshot = cloneItems(itemsRef.current);
      let changed = false;
      draggingRef.current = true;
      setActiveIndex(it.index);
      setCtxMenu(null);
      document.body.style.userSelect = 'none';

      const snapVal = (v: number) => (snapRef.current ? Math.round(v / GRID) * GRID : Math.round(v));

      const onMove = (ev: PointerEvent) => {
        const dx = (ev.clientX - startX) / scaleRef.current;
        const dy = (ev.clientY - startY) / scaleRef.current;
        if (Math.abs(dx) < 0.4 && Math.abs(dy) < 0.4 && !changed) return;
        changed = true;
        const gridOn = snapRef.current && !ev.altKey;
        const guideEnabled = !ev.altKey;

        if (mode === 'move') {
          let rawX = orig.x + dx;
          let rawY = orig.y + dy;
          rawX = clampNum(rawX, 0, BOARD_W - orig.w);
          rawY = clampNum(rawY, 0, BOARD_H - orig.h);
          const snapRes = computeSnap(
            {left: rawX, centerX: rawX + orig.w / 2, right: rawX + orig.w, top: rawY, centerY: rawY + orig.h / 2, bottom: rawY + orig.h},
            groupIndices,
            guideEnabled,
          );
          let nx = rawX + snapRes.dx;
          let ny = rawY + snapRes.dy;
          if (snapRes.dx === 0) nx = snapVal(nx);
          if (snapRes.dy === 0) ny = snapVal(ny);
          nx = clampNum(nx, 0, BOARD_W - orig.w);
          ny = clampNum(ny, 0, BOARD_H - orig.h);
          setGuides(snapRes.lines);
          setHud({x: Math.round(nx), y: Math.round(ny), w: orig.w, h: orig.h});

          const effDx = nx - orig.x;
          const effDy = ny - orig.y;
          const next = itemsRef.current.map((p) => {
            const go = groupOrig.get(p.index);
            if (!go) return p;
            return {
              ...p,
              x: Math.round(clampNum(go.x + effDx, 0, BOARD_W - p.w)),
              y: Math.round(clampNum(go.y + effDy, 0, BOARD_H - p.h)),
            };
          });
          applyLocal(next);
        } else {
          let {x, y, w, h} = orig;
          if (mode.indexOf('e') !== -1) w = orig.w + dx;
          if (mode.indexOf('s') !== -1) h = orig.h + dy;
          if (mode.indexOf('w') !== -1) w = orig.w - dx;
          if (mode.indexOf('n') !== -1) h = orig.h - dy;
          w = clampNum(w, 160, BOARD_W);
          h = clampNum(h, 80, BOARD_H);
          x = mode.indexOf('w') !== -1 ? orig.x + orig.w - w : orig.x;
          y = mode.indexOf('n') !== -1 ? orig.y + orig.h - h : orig.y;

          const edges: {left?: number; right?: number; top?: number; bottom?: number} = {};
          if (mode.indexOf('w') !== -1) edges.left = x;
          if (mode.indexOf('e') !== -1) edges.right = x + w;
          if (mode.indexOf('n') !== -1) edges.top = y;
          if (mode.indexOf('s') !== -1) edges.bottom = y + h;
          const snapRes = computeSnap(edges, groupIndices, guideEnabled);
          let lineMovedX = false, lineMovedY = false;
          if (mode.indexOf('w') !== -1 && snapRes.dx !== 0) {
            const right = orig.x + orig.w;
            x = clampNum(x + snapRes.dx, 0, right - 160);
            w = right - x;
            lineMovedX = true;
          } else if (mode.indexOf('e') !== -1 && snapRes.dx !== 0) {
            w = clampNum(w + snapRes.dx, 160, BOARD_W - orig.x);
            lineMovedX = true;
          }
          if (mode.indexOf('n') !== -1 && snapRes.dy !== 0) {
            const bottom = orig.y + orig.h;
            y = clampNum(y + snapRes.dy, 0, bottom - 80);
            h = bottom - y;
            lineMovedY = true;
          } else if (mode.indexOf('s') !== -1 && snapRes.dy !== 0) {
            h = clampNum(h + snapRes.dy, 80, BOARD_H - orig.y);
            lineMovedY = true;
          }
          if (!lineMovedX && gridOn) {
            if (mode.indexOf('w') !== -1) {
              const right = orig.x + orig.w;
              x = clampNum(snapVal(x), 0, right - 160);
              w = right - x;
            } else if (mode.indexOf('e') !== -1) {
              w = clampNum(snapVal(w), 160, BOARD_W - orig.x);
            }
          }
          if (!lineMovedY && gridOn) {
            if (mode.indexOf('n') !== -1) {
              const bottom = orig.y + orig.h;
              y = clampNum(snapVal(y), 0, bottom - 80);
              h = bottom - y;
            } else if (mode.indexOf('s') !== -1) {
              h = clampNum(snapVal(h), 80, BOARD_H - orig.y);
            }
          }
          w = Math.round(w);
          h = Math.round(h);
          x = Math.round(x);
          y = Math.round(y);
          setGuides(snapRes.lines.filter((l) =>
            (l.orient === 'v' && ((mode.indexOf('w') !== -1 && l.pos === x) || (mode.indexOf('e') !== -1 && l.pos === x + w))) ||
            (l.orient === 'h' && ((mode.indexOf('n') !== -1 && l.pos === y) || (mode.indexOf('s') !== -1 && l.pos === y + h)))
          ));
          setHud({x, y, w, h});
          const next = itemsRef.current.map((p) => (p.index === it.index ? {...p, x, y, w, h} : p));
          applyLocal(next);
        }
      };

      const onUp = () => {
        window.removeEventListener('pointermove', onMove);
        window.removeEventListener('pointerup', onUp);
        window.removeEventListener('pointercancel', onUp);
        document.body.style.userSelect = '';
        draggingRef.current = false;
        setActiveIndex(null);
        setGuides([]);
        setHud(null);
        if (changed) {
          pushUndo(snapshot);
          commitBoxes(itemsRef.current);
        }
      };

      window.addEventListener('pointermove', onMove);
      window.addEventListener('pointerup', onUp);
      window.addEventListener('pointercancel', onUp);
    };

    const monitorMap = useMemo(() => {
      if (edit || items.length === 0) return null;
      let minX = Infinity;
      let maxR = -Infinity;
      items.forEach((it) => {
        minX = Math.min(minX, it.x);
        maxR = Math.max(maxR, it.x + it.w);
      });
      const span = maxR - minX;
      if (span <= 0) return null;
      const targetLeft = Math.max(0, (minX + (BOARD_W - maxR)) / 2);
      const targetSpan = BOARD_W - 2 * targetLeft;
      return {minX, targetLeft, k: targetSpan / span};
    }, [edit, items]);

    const isFit = Math.abs(zoomFactor - 1) < 0.001;
    const selSet = new Set(selected);
    const singleItem = selected.length === 1 ? items.find((p) => p.index === selected[0]) : undefined;

    return (
      <div ref={outerRef} style={{width: '100%', height: outerH, minHeight: 0, display: 'flex', flexDirection: 'column'}}>
        {edit && toolSlot && createPortal(
          <div className="canvas-tools-right">
            <button type="button" className={`tool-btn ${snap ? 'active' : ''}`} title="20px 网格吸附（按住 Alt 临时关闭）" onClick={() => setSnap((v) => !v)}>
              网格吸附
            </button>
            <button type="button" className={`tool-btn ${guidesOn ? 'active' : ''}`} title="拖动时自动磁吸相邻组件边缘/中线并显示参考线" onClick={() => setGuidesOn((v) => !v)}>
              智能参考线
            </button>
            <button
              type="button"
              className="tool-btn"
              onClick={() => {
                pushUndo(itemsRef.current);
                wsBridge.sendCmd({type: 'edit_widget', action: 'auto_pack'});
              }}
              title="按组件宽度自动无重叠排列（可撤销）"
            >
              自动排版
            </button>
            <span className="tool-sep" />
            <button type="button" className="tool-btn" disabled={!undoStack.length} onClick={undo} title="撤销 (Ctrl+Z)">
              撤销
            </button>
            <button type="button" className="tool-btn" disabled={!redoStack.length} onClick={redo} title="重做 (Ctrl+Y)">
              重做
            </button>
            <span className="tool-sep" />
            <button type="button" className="tool-btn zoom-btn" onClick={() => setZoomFactor((z) => Math.max(0.5, +(z - 0.1).toFixed(2)))}>−</button>
            <button type="button" className={`tool-btn ${isFit ? 'active' : ''}`} title="恢复适应屏幕" onClick={() => setZoomFactor(1)}>
              {isFit ? '适应屏幕' : `${Math.round(scale * 100)}%`}
            </button>
            <button type="button" className="tool-btn zoom-btn" onClick={() => setZoomFactor((z) => Math.min(2, +(z + 0.1).toFixed(2)))}>+</button>
          </div>,
          toolSlot,
        )}
        {edit && selected.length > 0 && (
          <div className="canvas-toolbar">
            <div className="sel-inspector">
                {singleItem ? (
                  <div className="sel-num-group">
                    <NumBox label="X" value={singleItem.x} min={0} max={BOARD_W} onCommit={(v) => applySingleBox('x', v)} />
                    <NumBox label="Y" value={singleItem.y} min={0} max={BOARD_H} onCommit={(v) => applySingleBox('y', v)} />
                    <NumBox label="W" value={singleItem.w} min={160} max={BOARD_W} onCommit={(v) => applySingleBox('w', v)} />
                    <NumBox label="H" value={singleItem.h} min={80} max={BOARD_H} onCommit={(v) => applySingleBox('h', v)} />
                  </div>
                ) : (
                  <span className="sel-count-tag">多选 {selected.length} 项</span>
                )}
                <span className="tool-sep" />
                <button type="button" className="tool-btn" onClick={() => alignSelected('left')}>左对齐</button>
                <button type="button" className="tool-btn" onClick={() => alignSelected('top')}>顶对齐</button>
                {selected.length >= 2 && (
                  <>
                    <button type="button" className="tool-btn" onClick={() => alignSelected('right')}>右对齐</button>
                    <button type="button" className="tool-btn" onClick={() => alignSelected('bottom')}>底对齐</button>
                  </>
                )}
                {selected.length >= 3 && (
                  <>
                    <button type="button" className="tool-btn" onClick={() => alignSelected('hdist')}>水平等距</button>
                    <button type="button" className="tool-btn" onClick={() => alignSelected('vdist')}>垂直等距</button>
                  </>
                )}
                {singleItem && (
                  <>
                    <span className="tool-sep" />
                    <button type="button" className="tool-btn" onClick={() => wsBridge.sendCmd({type: 'edit_widget', action: 'bring_front', index: singleItem.index})}>置前</button>
                    <button type="button" className="tool-btn" onClick={() => wsBridge.sendCmd({type: 'edit_widget', action: 'duplicate', index: singleItem.index})}>复制</button>
                  </>
                )}
                <button type="button" className="tool-btn danger-btn" onClick={() => removeIndices(selected)}>
                  删除{selected.length > 1 ? ` (${selected.length})` : ''}
                </button>
                <button type="button" className="tool-btn" onClick={() => setSelected([])}>取消选择</button>
              </div>
            </div>
          )}
        <div ref={areaRef} className="canvas-area" style={{overflow: edit && !isFit && zoomFactor > 1 ? 'auto' : 'hidden'}}>
          <div
            style={edit
              ? {width: BOARD_W * scale, height: BOARD_H * scale, position: 'relative', margin: isFit ? '0 auto' : 0, flexShrink: 0}
              : {width: '100%', height: '100%', position: 'relative'}}
          >
            <div
              className={`free-canvas ${edit ? 'free-canvas-edit' : 'free-canvas-monitor'}`}
              style={edit
                ? {
                    position: 'absolute', left: 0, top: 0, width: BOARD_W, height: BOARD_H,
                    transform: `scale(${scale})`, transformOrigin: '0 0',
                    ['--inv-scale' as any]: String(invScale),
                  }
                : {position: 'absolute', left: 0, top: 0, width: '100%', height: '100%'}}
              onPointerDown={(e) => {
                if (edit && e.target === e.currentTarget) setSelected([]);
              }}
            >
              {items.map((it) => {
                const isActive = activeIndex === it.index;
                const isSelected = selSet.has(it.index);
                const mx = monitorMap ? monitorMap.targetLeft + (it.x - monitorMap.minX) * monitorMap.k : it.x;
                const mw = monitorMap ? it.w * monitorMap.k : it.w;
                const cellPos: React.CSSProperties = edit
                  ? {left: it.x, top: it.y, width: it.w, height: it.h}
                  : {
                      left: `${(mx / BOARD_W) * 100}%`,
                      top: `${(it.y / BOARD_H) * 100}%`,
                      width: `${(mw / BOARD_W) * 100}%`,
                      height: `${(it.h / BOARD_H) * 100}%`,
                    };
                return (
                  <div
                    key={it.id}
                    className={`free-cell ${edit ? 'free-cell-edit' : ''} ${isActive ? 'free-cell-active' : ''} ${edit && isSelected ? 'free-cell-selected' : ''}`}
                    style={{
                      position: 'absolute', ...cellPos,
                      zIndex: it.z || (it.index + 1),
                    }}
                    onPointerDown={(e) => {
                      if (!edit) return;
                      const el = e.target as HTMLElement | null;
                      if (el && el.closest(INTERACTIVE_SELECTOR)) return;
                      startPointer(e, it, 'move');
                    }}
                    onContextMenu={(e) => {
                      if (!edit) return;
                      e.preventDefault();
                      e.stopPropagation();
                      if (!selSet.has(it.index)) setSelected([it.index]);
                      setCtxMenu({x: e.clientX, y: e.clientY, index: it.index});
                    }}
                  >
                    {edit && (isSelected || isActive) && (
                      <div
                        className="free-edit-bar"
                        style={{transform: `scale(${invScale})`, transformOrigin: 'top right', top: 6 * invScale, right: 6 * invScale, maxWidth: 'none'}}
                        onPointerDown={(e) => e.stopPropagation()}
                      >
                        <span
                          className="free-drag-handle"
                          title="按住拖动（Ctrl+点击多选）"
                          onPointerDown={(e) => startPointer(e, it, 'move')}
                        >
                          ⠿ {it.title || it.type}
                        </span>
                        <button
                          type="button"
                          className="mini-btn"
                          title="置于顶层"
                          onClick={() => wsBridge.sendCmd({type: 'edit_widget', action: 'bring_front', index: it.index})}
                        >
                          置前
                        </button>
                        <button
                          type="button"
                          className="mini-btn"
                          title="复制此组件"
                          onClick={() => wsBridge.sendCmd({type: 'edit_widget', action: 'duplicate', index: it.index})}
                        >
                          复制
                        </button>
                        <button
                          type="button"
                          className="mini-btn del-btn"
                          title="移除此组件"
                          onClick={() => removeIndices(selSet.has(it.index) && selected.length > 1 ? selected : [it.index])}
                        >
                          ×
                        </button>
                      </div>
                    )}
                    {edit && (isSelected || isActive) && handleStyles(scale).map((hd) => (
                      <div
                        key={hd.dir}
                        className={`rh rh-${hd.dir}`}
                        style={{position: 'absolute', cursor: hd.cursor, ...hd.style}}
                        onPointerDown={(e) => startPointer(e, it, hd.dir)}
                      />
                    ))}
                    {edit && isActive && hud && (
                      <div
                        className="free-hud"
                        style={{transform: `scale(${invScale})`, transformOrigin: 'bottom left', left: 0, bottom: `calc(100% + ${6 * invScale}px)`}}
                      >
                        <span>X {hud.x}</span><span>Y {hud.y}</span><i /> <span>W {hud.w}</span><span>H {hud.h}</span>
                      </div>
                    )}
                    <div style={{width: '100%', height: '100%', display: 'flex', flexDirection: 'column', minHeight: 0, pointerEvents: edit ? 'auto' : 'auto'}}>
                      {buildChild(it.id)}
                    </div>
                  </div>
                );
              })}
              {edit && guides.map((g, i) => (
                g.orient === 'v' ? (
                  <div key={'gv' + i} className="smart-guide" style={{position: 'absolute', left: g.pos, top: 0, bottom: 0, width: 1.2 * invScale}} />
                ) : (
                  <div key={'gh' + i} className="smart-guide" style={{position: 'absolute', top: g.pos, left: 0, right: 0, height: 1.2 * invScale}} />
                )
              ))}
            </div>
          </div>
        </div>

        {edit && ctxMenu && (
          <div
            className="ctx-menu"
            style={{left: Math.min(ctxMenu.x, window.innerWidth - 170), top: Math.min(ctxMenu.y, window.innerHeight - 250)}}
            onPointerDown={(e) => e.stopPropagation()}
            onContextMenu={(e) => e.preventDefault()}
          >
            <button type="button" className="ctx-item" onClick={() => { wsBridge.sendCmd({type: 'edit_widget', action: 'bring_front', index: ctxMenu.index}); setCtxMenu(null); }}>置于顶层</button>
            <button type="button" className="ctx-item" onClick={() => { wsBridge.sendCmd({type: 'edit_widget', action: 'duplicate', index: ctxMenu.index}); setCtxMenu(null); }}>复制组件</button>
            <div className="ctx-sep" />
            <button type="button" className="ctx-item" onClick={() => { alignSelected('left'); setCtxMenu(null); }}>左对齐</button>
            <button type="button" className="ctx-item" onClick={() => { alignSelected('top'); setCtxMenu(null); }}>顶对齐</button>
            {selected.length >= 3 && (
              <>
                <button type="button" className="ctx-item" onClick={() => { alignSelected('hdist'); setCtxMenu(null); }}>水平等距分布</button>
                <button type="button" className="ctx-item" onClick={() => { alignSelected('vdist'); setCtxMenu(null); }}>垂直等距分布</button>
              </>
            )}
            <div className="ctx-sep" />
            <button
              type="button"
              className="ctx-item danger"
              onClick={() => {
                const target = selSet.has(ctxMenu.index) && selected.length > 1 ? selected : [ctxMenu.index];
                removeIndices(target);
                setCtxMenu(null);
              }}
            >
              删除组件
            </button>
          </div>
        )}
      </div>
    );
  },
);

const runFlowFn = createFunctionImplementation(
  {
    name: 'runFlow',
    description: 'Run a recipe flow asynchronously by flow name.',
    returnType: 'string',
    schema: z.object({flowRef: CommonSchemas.DynamicString}),
  },
  (args: {flowRef?: unknown}) => {
    wsBridge.sendCmd({type: 'run_flow', flowRef: String(args.flowRef)});
    return 'triggered';
  },
);

const setParamFn = createFunctionImplementation(
  {
    name: 'setParam',
    description: 'Update a node parameter in the running engine.',
    returnType: 'string',
    schema: z.object({nodeId: z.string(), key: z.string(), value: z.any()}),
  },
  (args: {nodeId?: unknown; key?: unknown; value?: unknown}) => {
    wsBridge.sendCmd({type: 'set_param', nodeId: String(args.nodeId), key: String(args.key), value: args.value});
    return 'ok';
  },
);

const tcpTriggerFn = createFunctionImplementation(
  {
    name: 'tcpTrigger',
    description: 'Simulate an incoming TCP text command (e.g. weld_surface,trigger).',
    returnType: 'string',
    schema: z.object({text: CommonSchemas.DynamicString.optional()}),
  },
  (args: {text?: unknown}) => {
    wsBridge.sendCmd({type: 'tcp_trigger', text: String(args.text || 'weld_surface,trigger')});
    return 'sent';
  },
);

export const VISION_INSTRUCTIONS = [
  'Vision components for industrial machine vision dashboards:',
  '- VisionHeader {title, statusText?, editMode?}: sleek dashboard header bar (auto-hidden when editMode is false).',
  '- VisionBoard {children, boardItems?, editMode?}: freeform 1600x900 canvas container.',
  '- VisionPanel {children, growIds?}: card panel filling its canvas box; children listed in growIds stretch vertically.',
  '- VisionImageView {title, src, overlays?, okNg?, statusLabel?}: displays camera node output image with optional bounding-box overlays and OK/NG badge.',
  '- OkNgBadge {label, ok}: displays a large OK/NG status pill.',
  '- MetricCard {title, value, unit?, decimals?, sub?}: numeric KPI card.',
  '- TrendChart {title, points?, unit?}: numeric trend line chart (points is an array of numbers).',
  '- QueueTable {title?, columns?, rows?}: table showing queue rows or key-value pairs.',
  '- CommLogView {title?, logs?}: monospace communication log console.',
  'Layout rules: VisionBoard is the root freeform canvas container. Compose panels with VisionPanel, Row, Text, Button, TextField.',
  'Use action.functionCall with @call "runFlow" (args {flowRef}), "setParam" (args {nodeId, key, value}), "tcpTrigger" (args {text}) for local engine control without LLM turns.',
].join('\n');

export const visionCatalog = new Catalog(
  VISION_CATALOG_ID,
  '1.0',
  [
    ...(Array.from(basicCatalog.components.values()) as any[]),
    VisionHeader,
    VisionBoard,
    VisionPanel,
    VisionImageView,
    OkNgBadge,
    MetricCard,
    TrendChart,
    QueueTable,
    CommLogView,
  ],
  [
    ...(Array.from(basicCatalog.functions.values()) as any[]),
    runFlowFn,
    setParamFn,
    tcpTriggerFn,
  ] as any,
  basicCatalog.themeSchema,
  VISION_INSTRUCTIONS,
);
