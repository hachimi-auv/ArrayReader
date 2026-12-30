// Error types with stable machine-readable codes. ZH: 带稳定机器码的错误类型（界面可据此本地化）。

export interface ErrorIssue {
  code: string;
  message: string;
  path?: string;
}

export class SensorError extends Error {
  readonly code: string;
  readonly details: Record<string, unknown>;

  constructor(code: string, message: string, details: Record<string, unknown> = {}) {
    super(message);
    this.name = new.target.name;
    this.code = code;
    this.details = details;
  }
}

/** ZH: 校验失败；path 为字段路径（如 device.revisions[0].points[2]）。 EN: Validation failure with a field path. */
export class SensorValidationError extends SensorError {
  readonly path: string;

  constructor(code: string, message: string, path = '', details: Record<string, unknown> = {}) {
    super(code, path ? path + ': ' + message : message, { ...details, path });
    this.path = path;
  }
}

export class UnsupportedSchemaError extends SensorValidationError {
  constructor(message: string, path = '', details: Record<string, unknown> = {}) {
    super('unsupported_schema', message, path, details);
  }
}

/** ZH: 导入文件/大小/JSON 解析失败。 EN: Import file, size or JSON parsing failure. */
export class SensorImportError extends SensorError {}

/** ZH: 单位歧义或不支持；歧义统一拒绝，不静默按 Ω/Pa 处理。 EN: Ambiguous or unsupported unit; ambiguity is always rejected, never silently treated as Ω/Pa. */
export class UnitError extends SensorError {
  readonly kind: 'resistance' | 'pressure';
  readonly raw: string;
  readonly problem: 'ambiguous' | 'unsupported' | 'not_string';

  constructor(kind: 'resistance' | 'pressure', raw: string, problem: 'ambiguous' | 'unsupported' | 'not_string', message?: string) {
    const code = problem === 'ambiguous' ? 'unit_ambiguous' : problem === 'not_string' ? 'unit_not_string' : 'unit_unsupported';
    super(code, message ?? (problem === 'ambiguous'
      ? 'Ambiguous ' + kind + ' unit: ' + JSON.stringify(raw)
      : problem === 'not_string'
        ? 'Unit must be a string for ' + kind
        : 'Unsupported ' + kind + ' unit: ' + JSON.stringify(raw)), { kind, raw, problem });
    this.kind = kind;
    this.raw = raw;
    this.problem = problem;
  }
}

export class MappingValidationError extends SensorError {
  readonly issues: ErrorIssue[];

  constructor(issues: ErrorIssue[], message?: string) {
    super('mapping_invalid', message ?? ('Invalid wiring mapping (' + issues.length + ' issue(s)): ' + (issues[0]?.code ?? 'unknown')), { issues });
    this.issues = issues;
  }
}

export class WiringPresetError extends SensorError {
  readonly issues: ErrorIssue[];

  constructor(code: string, message: string, issues: ErrorIssue[] = []) {
    super(code, message, { issues });
    this.issues = issues;
  }
}
