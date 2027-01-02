// Per-board display pipeline registry (one DisplayPipeline per board id).
// 每板显示管线注册表（一个 boardId 对应一个 DisplayPipeline）。
import { DisplayPipeline, type DisplayPipelineOptions } from './displayPipeline';

const pipelines = new Map<string, DisplayPipeline<unknown>>();

/**
 * Create or update the pipeline for a board. Repeated calls reuse the existing instance (keeping accumulated
 * stats); provided setting/detectedHz/sinks are applied to it.
 * 创建或更新某板的显示管线；重复调用复用已有实例（保留累计统计），并应用新的设置/上限/sink。
 */
export function ensureBoardDisplayPipeline<TFrame = unknown>(boardId: string, options: DisplayPipelineOptions<TFrame> = {}): DisplayPipeline<TFrame> {
  const existing = pipelines.get(boardId) as DisplayPipeline<TFrame> | undefined;
  if (existing && !existing.isDestroyed) {
    if (options.setting !== undefined) existing.setSetting(options.setting);
    if (options.detectedHz !== undefined) existing.setDetectedHz(options.detectedHz);
    if (options.onDraw !== undefined) existing.setDrawSink(options.onDraw);
    if (options.onPublish !== undefined) existing.setPublishSink(options.onPublish);
    return existing;
  }
  if (existing) pipelines.delete(boardId);
  const created = new DisplayPipeline<TFrame>(options);
  pipelines.set(boardId, created as DisplayPipeline<unknown>);
  return created;
}

/** Look up the pipeline for a board without creating one. / 查询某板管线（不创建）。 */
export function getBoardDisplayPipeline<TFrame = unknown>(boardId: string | null | undefined): DisplayPipeline<TFrame> | null {
  if (!boardId) return null;
  const found = pipelines.get(boardId) as DisplayPipeline<TFrame> | undefined;
  if (found && !found.isDestroyed) return found;
  return null;
}

/** Destroy and remove the pipeline for a board (board removed/disconnected). / 销毁并移除某板管线。 */
export function releaseBoardDisplayPipeline(boardId: string): void {
  const pipeline = pipelines.get(boardId);
  if (!pipeline) return;
  pipelines.delete(boardId);
  pipeline.destroy();
}

/** Destroy all pipelines (tests / page teardown). / 销毁全部管线（测试/页面卸载）。 */
export function clearBoardDisplayPipelines(): void {
  for (const [id, pipeline] of Array.from(pipelines.entries())) {
    pipelines.delete(id);
    pipeline.destroy();
  }
}

/** Snapshot of the registry (read-only use). / 注册表快照（只读用途）。 */
export function listBoardDisplayPipelines(): Map<string, DisplayPipeline<unknown>> {
  return new Map(pipelines);
}

export function boardDisplayPipelineCount(): number {
  return pipelines.size;
}
