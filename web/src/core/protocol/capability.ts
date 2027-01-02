// Control admission and rate capability evaluation with explicit status codes.
// 控制准入与帧率能力评估：明确返回状态码，方便 UI/测试与桌面 rate_config.py 对拍。
import {
  CAP_CONTINUOUS, CAP_SINGLE, DIR_FWD, DIR_REV, MODE_P2, MODEL_L1, MODEL_SIM
} from './constants';
import type { Info } from './types';
import { identityGate } from './profiles';

export type TransportKind = 'sim' | 'serial';

export type RateStatusCode =
  | 'ok' | 'no_board' | 'no_handshake' | 'conflict' | 'readonly' | 'not_controllable'
  | 'sim_spoofed' | 'unregistered_model' | 'unregistered_configuration'
  | 'invalid_bidir' | 'invalid_mode_table' | 'mode_unsupported' | 'direction_unsupported'
  | 'zero_limit' | 'continuous_disabled' | 'single_unsupported'
  | 'identity_unverified' | 'identity_conflict' | 'invalid_identity' | 'layout_unsupported';

export interface ControlOptions {
  boardPresent?: boolean;
  conflict?: string;
  readonlyReason?: string;
  controllable?: boolean;
}

export interface CapabilityEvaluation {
  ok: boolean;
  status: RateStatusCode;
  continuous_ok: boolean;
  single_ok: boolean;
  rate_required: boolean;
  limit_mhz: number;
  limit_source: '' | 'bidir' | 'mode' | 'max_port' | 'max_acq';
  mode_limit_mhz: number;
  bidir_limit_mhz: number | null;
}

/** Admission check before any START is built. Web-specific stricter rules are explicit. */
export function evaluateControl(info: Info | null, transport: TransportKind, opts: ControlOptions = {}): { ok: boolean; status: RateStatusCode } {
  if (opts.boardPresent === false) return { ok: false, status: 'no_board' };
  if (!info) return { ok: false, status: 'no_handshake' };
  if (opts.conflict) return { ok: false, status: 'conflict' };
  if (opts.readonlyReason) return { ok: false, status: 'readonly' };
  if (opts.controllable === false) return { ok: false, status: 'not_controllable' };
  // V1.1 clue (0x22 or 0x23 present): identity gate applies to both legacy START and START_PROFILE.
  // 出现任一 V1.1 线索时，身份门禁对新旧 START 同时生效；无新 TLV 的旧固件保持原行为。
  if (info.identityPresent || info.profileTablePresent) {
    const gate = identityGate(info);
    if (!gate.canStart) {
      if (gate.code === 'unverified') return { ok: false, status: 'identity_unverified' };
      if (gate.code === 'conflict') return { ok: false, status: 'identity_conflict' };
      if (gate.code === 'layout_unsupported') return { ok: false, status: 'layout_unsupported' };
      return { ok: false, status: 'invalid_identity' };
    }
  }
  if (transport === 'serial') {
    if (info.model === MODEL_SIM) return { ok: false, status: 'sim_spoofed' };
    if (info.model !== MODEL_L1) return { ok: false, status: 'unregistered_model' };
    if (info.rows !== 12 || info.cols !== 12 || info.fmt !== 1 || info.mapId !== 1) {
      return { ok: false, status: 'unregistered_configuration' };
    }
    if (info.bidirProblem) return { ok: false, status: 'invalid_bidir' };
    if (info.bidir) return { ok: false, status: 'invalid_bidir' };
    if (info.modeTableProblem) return { ok: false, status: 'invalid_mode_table' };
    if (info.modeTablePresent && info.modeTable.length === 0) return { ok: false, status: 'mode_unsupported' };
    return { ok: true, status: 'ok' };
  }
  // Simulation transport accepts registered simulators L1 and SIM 0xFF01 only.
  if (info.model === MODEL_L1) {
    if (info.bidirProblem) return { ok: false, status: 'invalid_bidir' };
    if (info.modeTableProblem) return { ok: false, status: 'invalid_mode_table' };
    if (info.modeTablePresent && info.modeTable.length === 0) return { ok: false, status: 'mode_unsupported' };
    return { ok: true, status: 'ok' };
  }
  if (info.model === MODEL_SIM) {
    if (info.bidirProblem) return { ok: false, status: 'invalid_bidir' };
    if (info.modeTableProblem) return { ok: false, status: 'invalid_mode_table' };
    if (info.modeTablePresent && info.modeTable.length === 0) return { ok: false, status: 'mode_unsupported' };
    if (!info.bidir) return { ok: false, status: 'mode_unsupported' };
    return { ok: true, status: 'ok' };
  }
  return { ok: false, status: 'unregistered_model' };
}

function denial(status: RateStatusCode, single: boolean): CapabilityEvaluation {
  return {
    ok: false,
    status,
    continuous_ok: false,
    single_ok: false,
    rate_required: !single,
    limit_mhz: 0,
    limit_source: '',
    mode_limit_mhz: 0,
    bidir_limit_mhz: null
  };
}

interface LimitsRaw {
  cap: number;
  source: '' | 'bidir' | 'mode' | 'max_port' | 'max_acq';
  modeLimit: number;
  bidirLimit: number | null;
  singleAllowed: boolean;
}

/**
 * Full capability and limit evaluation for a mode/direction/single choice.
 * 与桌面 37 个能力场景逐字段对拍；Web 在未登记型号/伪装模拟板/空模式表/损坏扩展上更严格。
 */
export function evaluateRateCapability(info: Info | null, transport: TransportKind, mode: number, direction: number, single: boolean, opts: ControlOptions = {}): CapabilityEvaluation {
  const control = evaluateControl(info, transport, opts);
  if (!control.ok) return denial(control.status, single);
  if (!info) return denial('no_handshake', single);

  const capsSingle = (info.caps & CAP_SINGLE) !== 0;
  const capsContinuous = (info.caps & CAP_CONTINUOUS) !== 0;

  const finish = (raw: LimitsRaw): CapabilityEvaluation => {
    // Continuous fields are always reported, even when evaluating a single-read request.
    // 即使评估单次读取，也始终报告连续采集能力字段（与桌面一致）。
    const continuousOk = capsContinuous && raw.cap > 0;
    const limitMhz = capsContinuous ? raw.cap : 0;
    const limitSource = capsContinuous ? raw.source : '';
    const base: CapabilityEvaluation = {
      ok: false,
      status: 'ok',
      continuous_ok: continuousOk,
      single_ok: raw.singleAllowed,
      rate_required: !single,
      limit_mhz: limitMhz,
      limit_source: limitSource,
      mode_limit_mhz: raw.modeLimit,
      bidir_limit_mhz: raw.bidirLimit
    };
    if (single) {
      if (!raw.singleAllowed) return { ...base, status: 'single_unsupported' };
      return { ...base, ok: true, status: 'ok', rate_required: false };
    }
    if (!capsContinuous) return { ...base, status: 'continuous_disabled' };
    if (raw.cap === 0) return { ...base, status: 'zero_limit' };
    return { ...base, ok: true, status: 'ok' };
  };

  // L1 fixed-FWD family (both real and simulated L1).
  if (info.model === MODEL_L1) {
    if (direction !== DIR_FWD) return denial('direction_unsupported', single);
    let modeLimit = 0;
    let explicitMode = false;
    if (info.modeTablePresent) {
      const entry = info.modeTable.find((m) => m.mode === mode);
      if (!entry) return denial('mode_unsupported', single);
      modeLimit = entry.mhz;
      explicitMode = true;
    } else {
      if (mode !== MODE_P2) return denial('mode_unsupported', single);
      modeLimit = Math.min(info.maxAcqMhz, info.maxPortMhz);
      explicitMode = false;
    }
    const candidates: Array<{ value: number; source: LimitsRaw['source'] }> = [];
    if (explicitMode) candidates.push({ value: modeLimit, source: 'mode' });
    candidates.push({ value: info.maxPortMhz, source: 'max_port' });
    candidates.push({ value: info.maxAcqMhz, source: 'max_acq' });
    const priority: Record<string, number> = { bidir: 0, mode: 1, max_port: 2, max_acq: 3 };
    const minValue = Math.min(...candidates.map((c) => c.value));
    const minCandidate = candidates.filter((c) => c.value === minValue).sort((a, b) => priority[a.source]! - priority[b.source]!)[0]!;
    const singleAllowed = capsSingle && !(explicitMode && modeLimit === 0);
    return finish({ cap: minValue, source: minCandidate.source, modeLimit, bidirLimit: null, singleAllowed });
  }

  // SIM 0xFF01 bidirectional draft family.
  if (info.model === MODEL_SIM) {
    if (!info.bidir) return denial('mode_unsupported', single);
    if (direction !== DIR_FWD && direction !== DIR_REV) return denial('direction_unsupported', single);
    if (!(info.bidir.flags & direction)) return denial('direction_unsupported', single);
    const bidirLimitEntry = info.bidir.limits.find((l) => l.mode === mode && l.direction === direction);
    if (!bidirLimitEntry) return denial('mode_unsupported', single);
    const bidirLimit = bidirLimitEntry.mhz;
    let modeLimit = 0;
    let explicitMode = false;
    let tableMhz: number | null = null;
    if (info.modeTablePresent) {
      const entry = info.modeTable.find((m) => m.mode === mode);
      if (!entry) return denial('mode_unsupported', single);
      tableMhz = entry.mhz;
      modeLimit = tableMhz;
      explicitMode = true;
    } else {
      modeLimit = Math.min(info.maxAcqMhz, info.maxPortMhz, bidirLimit);
    }
    const candidates: Array<{ value: number; source: LimitsRaw['source'] }> = [
      { value: bidirLimit, source: 'bidir' },
      { value: info.maxPortMhz, source: 'max_port' },
      { value: info.maxAcqMhz, source: 'max_acq' }
    ];
    if (explicitMode && tableMhz !== null) candidates.push({ value: tableMhz, source: 'mode' });
    const priority: Record<string, number> = { bidir: 0, mode: 1, max_port: 2, max_acq: 3 };
    const minValue = Math.min(...candidates.map((c) => c.value));
    const minCandidate = candidates.filter((c) => c.value === minValue).sort((a, b) => priority[a.source]! - priority[b.source]!)[0]!;
    const singleAllowed = capsSingle && !(explicitMode && tableMhz === 0);
    return finish({ cap: minValue, source: minCandidate.source, modeLimit, bidirLimit, singleAllowed });
  }

  return denial('unregistered_model', single);
}

export interface RateRequestEvaluation {
  ok: boolean;
  code: string;
  effective_mhz: number;
}

/** Validate one concrete request against an already-evaluated capability. */
export function evaluateRateRequest(evalResult: CapabilityEvaluation, mhz: number, single: boolean): RateRequestEvaluation {
  if (!evalResult.ok) {
    // Capability-level denial; single reads do not require a rate.
    if (single) {
      if (evalResult.status === 'continuous_disabled' && evalResult.single_ok) return { ok: true, code: 'single_ignored', effective_mhz: 0 };
      return { ok: false, code: evalResult.status, effective_mhz: 0 };
    }
    return { ok: false, code: evalResult.status, effective_mhz: 0 };
  }
  if (single) return { ok: true, code: 'single_ignored', effective_mhz: 0 };
  if (!Number.isInteger(mhz)) return { ok: false, code: 'not_int', effective_mhz: 0 };
  if (mhz < 0) return { ok: false, code: 'negative', effective_mhz: 0 };
  if (mhz === 0) return { ok: false, code: 'zero', effective_mhz: 0 };
  if (mhz > 0xffffffff) return { ok: false, code: 'out_of_range', effective_mhz: 0 };
  if (mhz > evalResult.limit_mhz) return { ok: false, code: 'over_limit', effective_mhz: 0 };
  return { ok: true, code: 'ok', effective_mhz: mhz };
}

/** Convenience: validate request directly for UI using mode/direction/single/mhz. */
export function checkRateRequest(
  info: Info | null,
  transport: TransportKind,
  mode: number,
  direction: number,
  single: boolean,
  mhz: number,
  opts: ControlOptions = {}
): { capability: CapabilityEvaluation; request: RateRequestEvaluation } {
  const capability = evaluateRateCapability(info, transport, mode, direction, single, opts);
  return { capability, request: evaluateRateRequest(capability, mhz, single) };
}

export const CAPABILITY_STATUS_TEXT: Record<RateStatusCode, string> = {
  ok: 'ok',
  no_board: 'no board',
  no_handshake: 'no INFO handshake',
  conflict: 'identity or port conflict',
  readonly: 'read-only session',
  not_controllable: 'board is not controllable',
  sim_spoofed: 'serial device claims simulation model',
  unregistered_model: 'unregistered model',
  unregistered_configuration: 'unregistered L1 configuration',
  invalid_bidir: 'invalid bidirectional extension',
  invalid_mode_table: 'invalid mode table',
  mode_unsupported: 'mode unsupported',
  direction_unsupported: 'direction unsupported',
  zero_limit: 'maximum rate is zero',
  continuous_disabled: 'continuous acquisition disabled',
  single_unsupported: 'single read unsupported',
  identity_unverified: 'board identity unverified',
  identity_conflict: 'board identity conflict',
  invalid_identity: 'invalid identity TLV',
  layout_unsupported: 'unsupported hardware layout'
};
