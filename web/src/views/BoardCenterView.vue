<template>
  <div class="page-scroll" data-testid="boards-page">
    <div class="page-inner">
      <div class="page-header">
        <div>
          <h1>{{ t('boards.title') }}</h1>
          <p class="lead">{{ t('boards.subtitle') }}</p>
        </div>
        <div class="row gap-6 wrap">
          <button type="button" class="btn small" @click="openPage('welcome')"><AppIcon name="arrowLeft" :size="14" /> {{ t('tabs.welcome') }}</button>
          <button type="button" class="btn small" @click="openPage('tutorial')"><AppIcon name="tutorial" :size="14" /> {{ t('tutorial.title') }}</button>
        </div>
      </div>

      <div class="board-grid">
        <article
          v-for="card in cards"
          :key="card.id"
          class="board-card panel"
          :class="{ selected: selectedCard === card.id }"
          :data-testid="'board-card-' + card.id"
          @click="selectedCard = card.id"
        >
          <div class="board-art" :class="card.id">
            <svg v-if="card.id === 'l1'" viewBox="0 0 240 150" role="img" :aria-label="t('boards.l1.title')">
              <defs>
                <linearGradient id="l1pcb" x1="0" y1="0" x2="1" y2="1">
                  <stop offset="0" stop-color="var(--accent)" stop-opacity="0.18" />
                  <stop offset="1" stop-color="var(--accent)" stop-opacity="0.04" />
                </linearGradient>
              </defs>
              <rect x="22" y="16" width="196" height="118" rx="12" fill="url(#l1pcb)" stroke="var(--border)" />
              <g v-for="r in 12" :key="r">
                <g v-for="c in 12" :key="c">
                  <circle :cx="60 + (c - 1) * 8.4" :cy="37 + (r - 1) * 6.6" r="2.1" :fill="(r + c) % 4 === 0 ? 'var(--accent)' : 'var(--weak)'" :opacity="(r + c) % 4 === 0 ? 0.95 : 0.42" />
                </g>
              </g>
              <text x="60" y="125" font-size="8" fill="var(--weak)" font-family="monospace">12 × 12 ARRAY</text>
              <rect x="188" y="30" width="18" height="48" rx="4" fill="var(--panel)" stroke="var(--border)" />
              <rect x="192" y="38" width="10" height="8" rx="2" fill="var(--weak)" opacity=".55" />
              <text x="190" y="92" font-size="6.5" fill="var(--weak)" font-family="monospace">USB1</text>
              <rect x="188" y="100" width="18" height="20" rx="3" fill="var(--panel)" stroke="var(--border)" />
              <text x="190" y="129" font-size="6.5" fill="var(--weak)" font-family="monospace">USB2</text>
            </svg>
            <svg v-else viewBox="0 0 240 150" role="img" :aria-label="t('boards.sim32.title')">
              <rect x="24" y="16" width="192" height="118" rx="12" fill="url(#l1pcb)" stroke="var(--border)" />
              <rect x="72" y="30" width="96" height="88" rx="6" fill="var(--panel)" stroke="var(--border)" />
              <g v-for="r in 8" :key="r">
                <g v-for="c in 8" :key="c">
                  <rect :x="82 + (c - 1) * 9.2" :y="39 + (r - 1) * 8.8" width="6.4" height="5.8" rx="1.2" :fill="(r * 3 + c) % 5 === 0 ? 'var(--accent)' : 'var(--weak)'" :opacity="(r * 3 + c) % 5 === 0 ? 0.9 : 0.3" />
                </g>
              </g>
              <g v-for="i in 16" :key="i">
                <rect :x="40 + ((i - 1) % 8) * 21" :y="i <= 8 ? 22 : 128" width="13" height="4" rx="1" fill="var(--weak)" opacity=".45" />
              </g>
              <text x="86" y="132" font-size="7" fill="var(--weak)" font-family="monospace">32 × 32 SIM</text>
            </svg>
            <span class="badge board-status" :class="card.id === 'l1' ? 'ok' : 'warn'">{{ t(card.statusKey) }}</span>
          </div>
          <div class="board-body">
            <div class="board-title-row">
              <h2>{{ t(card.titleKey) }}</h2>
              <span class="badge">{{ t('boards.spec.array') }} {{ card.geometry }}</span>
            </div>
            <p class="muted small board-sub">{{ t(card.subtitleKey) }}</p>
            <p class="board-desc small">{{ t(card.descKey) }}</p>
            <dl class="spec-grid">
              <dt>{{ t('boards.spec.interface') }}</dt><dd>{{ t(card.ifaceKey) }}</dd>
              <dt>{{ t('boards.spec.modes') }}</dt><dd>{{ t(card.modesKey) }}</dd>
              <dt>{{ t('boards.spec.rate') }}</dt><dd>{{ t(card.rateKey) }}</dd>
              <dt>{{ t('boards.spec.resolution') }}</dt><dd>0.001 Hz · R16 0.125 Ω – 100 MΩ</dd>
              <dt>{{ t('boards.spec.temp') }}</dt><dd>{{ t(card.tempKey) }}</dd>
              <dt>{{ t('boards.spec.firmware') }}</dt><dd>{{ t(card.firmwareKey) }}</dd>
              <template v-if="card.id === 'l1'">
                <dt>{{ t('boards.spec.identity') }}</dt><dd>{{ t('boards.l1.identity') }}</dd>
                <dt>{{ t('boards.spec.strategy') }}</dt><dd>{{ t('boards.l1.strategy') }}</dd>
                <dt>{{ t('boards.spec.readonly') }}</dt><dd>{{ t('boards.l1.readonly') }}</dd>
              </template>
            </dl>
            <p v-if="card.id === 'l1'" class="callout info small mt-8" data-testid="firmware-readonly-note">{{ t('boards.l1.firmwareNote') }}</p>
            <ul class="bullets">
              <li>{{ t(card.bulletKey) }}</li>
            </ul>
            <details v-if="selectedCard === card.id" class="board-details">
              <summary>{{ t('boards.viewDiagram') }}</summary>
              <p class="muted xs mt-4">{{ card.id === 'l1' ? t('boards.realNote') : t('boards.simNote') }}</p>
            </details>
            <div class="board-actions">
              <button type="button" class="btn primary" :data-testid="'board-start-' + card.id" :disabled="adding === card.id" @click.stop="startSim(card.id)">
                <AppIcon name="play" :size="14" /> {{ adding === card.id ? t('sim.adding') : t('boards.startSim') }}
              </button>
              <button v-if="card.id === 'l1'" type="button" class="btn" data-testid="board-connect-real" @click.stop="openSerialDialog(); selectedCard = 'l1'">
                <AppIcon name="usb" :size="14" /> {{ t('boards.connectReal') }}
              </button>
              <button type="button" class="btn ghost" @click.stop="selectedCard = card.id">{{ t('boards.openDetails') }}</button>
            </div>
            <div v-if="card.id === 'l1'" class="variant-block" data-testid="l1-variants">
              <div class="variant-title">{{ t('boards.l1.variantsTitle') }}</div>
              <div class="variant-grid">
                <button type="button" class="btn small" data-testid="board-start-l1-h743" :disabled="adding === 'h743'" @click.stop="startVariant('h743')">
                  <AppIcon name="play" :size="12" /> {{ t('boards.l1.variantH743') }}
                </button>
                <button type="button" class="btn small" data-testid="board-start-l1-h743-exp" :disabled="adding === 'h743-exp'" @click.stop="startVariant('h743-exp')">
                  <AppIcon name="play" :size="12" /> {{ t('boards.l1.variantH743Exp') }}
                </button>
                <button type="button" class="btn small" data-testid="board-start-l1-h750" :disabled="adding === 'h750'" @click.stop="startVariant('h750')">
                  <AppIcon name="play" :size="12" /> {{ t('boards.l1.variantH750') }}
                </button>
                <button type="button" class="btn small" data-testid="board-start-l1-h750-exp" :disabled="adding === 'h750-exp'" @click.stop="startVariant('h750-exp')">
                  <AppIcon name="play" :size="12" /> {{ t('boards.l1.variantH750Exp') }}
                </button>
                <button type="button" class="btn small" data-testid="board-start-l1-legacy" :disabled="adding === 'legacy'" @click.stop="startVariant('legacy')">
                  <AppIcon name="history" :size="12" /> {{ t('boards.l1.variantLegacy') }}
                </button>
                <button type="button" class="btn small" data-testid="board-start-l1-unverified" :disabled="adding === 'unverified'" @click.stop="startVariant('unverified')">
                  <AppIcon name="warning" :size="12" /> {{ t('boards.l1.variantUnverified') }}
                </button>
                <button type="button" class="btn small" data-testid="board-start-l1-conflict" :disabled="adding === 'conflict'" @click.stop="startVariant('conflict')">
                  <AppIcon name="warning" :size="12" /> {{ t('boards.l1.variantConflict') }}
                </button>
              </div>
              <p class="muted xs mt-4">{{ t('boards.l1.variantsHint') }}</p>
            </div>
            <p v-if="card.id === 'l1' && !serialAvailable" class="callout warn small mt-8">{{ t('boards.connectUnsupported') }}</p>
          </div>
        </article>
      </div>

      <section class="current-board-panel panel mt-16">
        <div class="section-head">
          <h2 class="section-title">{{ t('boards.currentBoards') }}</h2>
          <span class="muted xs">{{ boards.length }} {{ t('common.sample') === 'Sample' ? 'boards' : '块板卡' }}</span>
        </div>
        <div v-if="boards.length === 0" class="empty-state">
          <AppIcon name="boards" :size="26" />
          <strong>{{ t('boards.noCurrent') }}</strong>
          <span>{{ t('boards.subtitle') }}</span>
        </div>
        <div v-else class="current-list">
          <div v-for="b in boards" :key="b.id" class="current-row" :class="{ selected: targetMode === 'board' && selectedBoardId === b.id }">
            <span class="state-dot" :class="b.state"></span>
            <div class="grow">
              <strong>{{ b.label }}</strong>
              <div class="muted xs">{{ b.sourceKind === 'sim' ? t('common.simulated') : t('common.real') }} · {{ stateLabel(b) }} · {{ b.info?.firmwareVersion ? t('status.fwVersion', { v: b.info.firmwareVersion }) : t('status.fwUnknown') }}</div>
              <div
                class="muted xs current-identity"
                data-testid="current-board-identity"
                :data-target="identityAttr(b, 'target')"
                :data-observed="identityAttr(b, 'observed')"
                :data-status="identityAttr(b, 'status')"
                :data-layout="identityAttr(b, 'layout')"
                :data-identity-ok="identityOk(b) ? 'true' : 'false'"
                :data-handshake-valid="handshakeValid(b) ? 'true' : 'false'"
                :data-port-conflict="portConflict(b) ? 'true' : 'false'"
              >{{ identityLine(b) }}</div>
            </div>
            <span v-if="b.info" class="badge">{{ t('status.protocol', { v: '1.' + b.info.minor }) }}</span>
            <button type="button" class="btn small" @click="selectBoard(b.id); openPage('heatmap')">{{ t('common.open') }} {{ t('menu.go.heatmap') }}</button>
            <button type="button" class="btn small" @click="openRemoveSimDialog(b.id)">{{ b.sourceKind === 'sim' ? t('sidebar.removeSim') : t('sidebar.disconnect') }}</button>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import AppIcon from '../components/AppIcon.vue';
import { t } from '../i18n';
import { openPage, toast } from '../app/ui';
import {
  addSimBoard, boards, firmwareReadOnlyForBoard, openRemoveSimDialog, openSerialDialog, selectBoard, selectedBoardId, targetMode
} from '../app/workbench';
import { identityGate } from '../core/protocol';
import { detectCapabilities } from '../app/capabilities';

type SimVariant = 'h743' | 'h750' | 'h743-exp' | 'h750-exp' | 'legacy' | 'unverified' | 'conflict';

const selectedCard = ref<'l1' | 'sim32'>('l1');
const adding = ref<string | null>(null);
const serialAvailable = computed(() => {
  if (typeof window !== 'undefined' && window.__ARRAYREADER_TEST__?.serialMode) return true;
  return detectCapabilities().serial;
});

const cards = [
  {
    id: 'l1' as const,
    titleKey: 'boards.l1.title', subtitleKey: 'boards.l1.subtitle', descKey: 'boards.l1.desc',
    statusKey: 'boards.l1.status', ifaceKey: 'boards.l1.iface', modesKey: 'boards.l1.modes',
    rateKey: 'boards.l1.rate', tempKey: 'boards.l1.temp', firmwareKey: 'boards.l1.firmware',
    bulletKey: 'boards.l1.bullets', geometry: '12×12'
  },
  {
    id: 'sim32' as const,
    titleKey: 'boards.sim32.title', subtitleKey: 'boards.sim32.subtitle', descKey: 'boards.sim32.desc',
    statusKey: 'boards.sim32.status', ifaceKey: 'boards.sim32.iface', modesKey: 'boards.sim32.modes',
    rateKey: 'boards.sim32.rate', tempKey: 'boards.sim32.temp', firmwareKey: 'boards.sim32.firmware',
    bulletKey: 'boards.sim32.bullets', geometry: '32×32'
  }
];

function stateLabel(b: { state: string }): string {
  const map: Record<string, string> = {
    idle: 'sidebar.idle', acquiring: 'sidebar.acquiring', single: 'timeline.step', starting: 'sidebar.connecting',
    stopping: 'sidebar.connecting', handshaking: 'sidebar.connecting', session_lost: 'sidebar.sessionLost',
    rejected: 'common.readOnly', error: 'error.title', disconnected: 'sidebar.disconnected'
  };
  return t(map[b.state] ?? 'sidebar.disconnected');
}

async function startSim(kind: 'l1' | 'sim32'): Promise<void> {
  adding.value = kind;
  try {
    await addSimBoard(kind);
  } finally {
    adding.value = null;
  }
}

/** Start an explicit V1.1/legacy L1 simulator variant; never auto-starts acquisition. / 启动明确的 V1.1/旧协议 L1 模拟变体，不自动启采。 */
async function startVariant(variant: SimVariant): Promise<void> {
  adding.value = variant;
  try {
    const options = { variant } as unknown as Parameters<typeof addSimBoard>[1];
    await addSimBoard('l1', options);
  } finally {
    adding.value = null;
  }
}

function targetText(target: number): string {
  if (target === 1) return t('boards.target.h750');
  if (target === 2) return t('boards.target.h743');
  return t('boards.target.unknown');
}

function statusText(status: number): string {
  if (status === 1) return t('boards.identity.consistent');
  if (status === 2) return t('boards.identity.conflict');
  return t('boards.identity.unverified');
}

function layoutText(layoutId: number): string {
  if (layoutId === 1) return 'layout01';
  return layoutId > 0 ? t('sidebar.layoutName', { id: layoutId }) : t('boards.target.unknown');
}

function handshakeValid(b: (typeof boards)[number]): boolean {
  return firmwareReadOnlyForBoard(b).handshakeValid;
}
function portConflict(b: (typeof boards)[number]): boolean {
  return firmwareReadOnlyForBoard(b).interfaceConflict;
}

/** Read-only identity line for the current-board row; never guesses target/layout from port names or preferences. */
function identityLine(b: (typeof boards)[number]): string {
  const info = b.info;
  if (!info) return '';
  const fw = firmwareReadOnlyForBoard(b);
  // Bind the row to a live handshake and suppress affirmative text after a dual-port identity conflict.
  // 行内容绑定有效握手；双口身份冲突后不显示肯定结论。
  if (!fw.handshakeValid) return t('boards.identity.noHandshake');
  if (fw.interfaceConflict) return t('boards.identity.portConflict');
  const hasV11Clue = Boolean(info.identityPresent || info.profileTablePresent);
  if (!hasV11Clue) return t('boards.identityLegacy');
  if (info.identityPresent && info.identityProblem) return t('boards.identityInvalid', { reason: info.identityProblem });
  const id = info.identity;
  if (!id) return t('boards.identityInvalid', { reason: 'identity_missing' });
  // The row must reflect evidence conflicts too: status=1 with contradictory Flash/DEV_ID/REV_ID is a conflict,
  // an incomplete status=1 proof is unverified, and never shows "evidence consistent".
  // 该行同样反映证据冲突：status=1 但 Flash/DEV_ID/REV_ID 矛盾显示冲突；证据不完整显示未验证；绝不显示“证据一致”。
  const gate = identityGate(info);
  let status = statusText(id.status);
  if (gate.code === 'conflict') status = t('boards.identity.conflict');
  else if (gate.code === 'unverified') status = t('boards.identity.unverified');
  else if (gate.code === 'layout_unsupported') status = t('boards.identity.layoutUnsupported');
  else if (gate.code === 'invalid') status = t('boards.identity.invalid');
  return t('boards.identityLine', {
    target: targetText(id.target),
    observed: targetText(id.observed),
    status,
    layout: layoutText(id.layoutId),
    boot: info.boot,
    version: info.firmwareVersion ?? t('boards.target.unknown')
  });
}

function identityAttr(b: (typeof boards)[number], field: 'target' | 'observed' | 'status' | 'layout'): string {
  const info = b.info;
  if (!info || (!info.identityPresent && !info.profileTablePresent)) return 'legacy';
  const id = info.identity;
  if (field === 'layout') return id ? String(id.layoutId) : 'none';
  return id ? String(id[field]) : 'none';
}

function identityOk(b: (typeof boards)[number]): boolean {
  return firmwareReadOnlyForBoard(b).identityConsistent;
}
</script>

<style scoped>
.board-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}
.board-card {
  overflow: hidden;
  cursor: pointer;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}
.board-card.selected {
  border-color: color-mix(in srgb, var(--accent) 55%, var(--border));
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--accent) 14%, transparent);
}
.board-art {
  position: relative;
  height: 160px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--panel-tint);
  border-bottom: 1px solid var(--border-soft);
  overflow: hidden;
}
.board-art svg { width: 260px; height: 150px; max-width: 90%; }
.board-status { position: absolute; top: 10px; right: 10px; }
.board-body { padding: 14px 16px 15px; }
.board-title-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.board-title-row h2 { font-size: var(--fs-lg); line-height: 1.3; }
.board-sub { margin-top: 3px; }
.board-desc { margin-top: 9px; line-height: 1.6; color: var(--text); }
.spec-grid {
  display: grid;
  grid-template-columns: 118px minmax(0, 1fr);
  gap: 5px 10px;
  margin: 12px 0 8px;
  padding: 10px 11px;
  border: 1px solid var(--border-soft);
  border-radius: var(--radius);
  background: var(--panel-soft);
  font-size: var(--fs-sm);
}
.spec-grid dt { color: var(--weak); }
.spec-grid dd { margin: 0; line-height: 1.45; }
.bullets { margin: 8px 0 0; padding-left: 17px; color: var(--weak); font-size: var(--fs-xs); line-height: 1.6; }
.board-details { margin-top: 9px; }
.board-details summary { cursor: pointer; font-size: var(--fs-sm); color: var(--accent); }
.board-actions { display: flex; gap: 7px; flex-wrap: wrap; margin-top: 13px; }
.variant-block { margin-top: 10px; padding: 9px 10px; border: 1px solid var(--border-soft); border-radius: var(--radius); background: var(--panel-soft); }
.variant-title { font-size: var(--fs-xs); font-weight: 650; letter-spacing: 0.02em; color: var(--weak); margin-bottom: 6px; }
.variant-grid { display: flex; gap: 5px; flex-wrap: wrap; }
.variant-grid .btn { padding-left: 7px; padding-right: 8px; }
.current-identity { margin-top: 2px; line-height: 1.45; overflow-wrap: anywhere; }
.current-board-panel { padding: 15px 16px; }
.current-list { display: flex; flex-direction: column; gap: 5px; }
.current-row {
  display: flex;
  align-items: center;
  gap: 9px;
  flex-wrap: wrap;
  padding: 8px 9px;
  border: 1px solid var(--border-soft);
  border-radius: var(--radius);
  background: var(--panel);
}
.current-row.selected { border-color: color-mix(in srgb, var(--accent) 40%, var(--border)); background: var(--panel-accent); }
.current-row strong { display: block; font-size: var(--fs-sm); }
.state-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--weak); flex: 0 0 auto; }
.state-dot.acquiring, .state-dot.single, .state-dot.idle { background: var(--ok); }
.state-dot.handshaking, .state-dot.starting { background: var(--warn); }
.state-dot.session_lost, .state-dot.error, .state-dot.rejected { background: var(--error); }
@media (max-width: 940px) {
  .board-grid { grid-template-columns: 1fr; }
}
@media (max-width: 560px) {
  .spec-grid { grid-template-columns: 96px minmax(0, 1fr); }
  .board-art { height: 130px; }
  .board-art svg { height: 124px; }
}
</style>
