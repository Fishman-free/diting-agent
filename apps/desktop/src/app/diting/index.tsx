/**
 * 谛听中心（/diting）——把三个高频入口从「设置」深处提到侧栏一级页面：
 *   模型与 API：主模型选择 + 自定义端点（URL / API Key / 模型），复用设置页同一组件，
 *               保存后同步刷新输入框的模型显示（与 SettingsView 的回调一致）。
 *   画像与记忆：USER.md / MEMORY.md + 谛听扩展画像（复用 DitingMemoryPanel）。
 *   手机同步：  启停局域网同步服务、扫码配对、设备管理（后端 /api/diting/mobile/*）。
 *
 * 之前的问题（CDP 实机取证）：这些功能都在，但唯一入口是标题栏一个无文字的
 * 齿轮图标，再往下两三层；用户看不到就等于没有。
 */
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router'

import {
  type DitingMobilePairing,
  type DitingMobileStatus,
  getDitingMobileStatus,
  pairDitingMobile,
  revokeDitingMobileDevice,
  startDitingMobile,
  stopDitingMobile
} from '@/api/diting'
import { Button } from '@/components/ui/button'
import { getGlobalModelInfo } from '@/hermes'
import { useI18n } from '@/i18n'
import type { DitingHubTranslations } from '@/i18n/types_diting_hub'
import { Cpu, Ear, QrCode, X } from '@/lib/icons'
import { fmtDayTime } from '@/lib/time'
import { notifyError } from '@/store/notifications'
import { $activeSessionId, setCurrentModel, setCurrentModelSource, setCurrentProvider } from '@/store/session'

import { useRouteEnumParam } from '../hooks/use-route-enum-param'
import { PageSearchShell } from '../page-search-shell'
import { SETTINGS_ROUTE } from '../routes'
import { CustomEndpointsSettings } from '../settings/custom-endpoints-settings'
import { DitingMemoryPanel } from '../settings/memory/diting-memory-panel'
import { ModelSettings } from '../settings/model-settings'
import { Pill, SettingsSection } from '../settings/primitives'

const HUB_TABS = ['model', 'memory', 'mobile'] as const

type HubTab = (typeof HUB_TABS)[number]

/** 模型保存后与 SettingsView 同款的联动：刷新模型选项缓存，空会话时同步输入框显示。 */
function useModelSaved() {
  const queryClient = useQueryClient()

  return useCallback(
    (provider?: string, model?: string) => {
      if (provider && model && !$activeSessionId.get()) {
        setCurrentModelSource('default')
        setCurrentProvider(provider)
        setCurrentModel(model)
      }

      void queryClient.invalidateQueries({ queryKey: ['model-options'] })
    },
    [queryClient]
  )
}

function CurrentModelLine({ h, version }: { h: DitingHubTranslations; version: number }) {
  const [label, setLabel] = useState<null | string>(null)

  useEffect(() => {
    let cancelled = false
    getGlobalModelInfo()
      .then(info => {
        if (!cancelled) {
          setLabel(info.model ? `${info.provider ? `${info.provider} · ` : ''}${info.model}` : '')
        }
      })
      .catch(() => {
        if (!cancelled) {
          setLabel('')
        }
      })

    return () => {
      cancelled = true
    }
  }, [version])

  return (
    <div className="flex flex-wrap items-center gap-2 text-sm" data-testid="diting-hub-current-model">
      <span className="text-muted-foreground">{h.currentModel}</span>
      {label === null ? null : <Pill tone={label ? 'success' : 'muted'}>{label || h.currentModelUnknown}</Pill>}
    </div>
  )
}

function ModelTab({ h }: { h: DitingHubTranslations }) {
  const navigate = useNavigate()
  const onSaved = useModelSaved()
  const [version, setVersion] = useState(0)

  const changed = (provider?: string, model?: string) => {
    onSaved(provider, model)
    setVersion(v => v + 1)
  }

  return (
    <div className="grid gap-6">
      <div className="grid gap-2">
        <p className="text-sm text-muted-foreground">{h.modelIntro}</p>
        <CurrentModelLine h={h} version={version} />
      </div>
      <ModelSettings onMainModelChanged={changed} subpage="main" />
      <SettingsSection icon={Cpu} title={h.endpointsTitle}>
        <p className="mb-3 text-xs text-muted-foreground">{h.endpointsIntro}</p>
        <CustomEndpointsSettings onConfigSaved={() => changed()} onMainModelChanged={changed} />
      </SettingsSection>
      <div>
        <Button onClick={() => navigate(`${SETTINGS_ROUTE}?tab=config:model`)} size="sm" type="button" variant="outline">
          {h.moreSettings}
        </Button>
      </div>
    </div>
  )
}

function PairingQr({ h, pairing }: { h: DitingHubTranslations; pairing: DitingMobilePairing }) {
  const [src, setSrc] = useState<null | string>(null)

  useEffect(() => {
    let cancelled = false
    void import('qrcode').then(QRCode =>
      QRCode.toDataURL(pairing.url, { errorCorrectionLevel: 'M', margin: 1, width: 224 }).then(url => {
        if (!cancelled) {
          setSrc(url)
        }
      })
    )

    return () => {
      cancelled = true
    }
  }, [pairing.url])

  return (
    <div className="flex flex-wrap items-start gap-4 rounded-lg border border-border bg-card p-3" data-testid="diting-hub-pairing">
      {src ? <img alt={pairing.url} className="size-40 rounded bg-white p-1" src={src} /> : <span className="size-40" />}
      <div className="grid min-w-0 flex-1 gap-2 text-sm">
        <span className="font-mono text-2xl tracking-[0.3em]">{pairing.code}</span>
        <span className="text-xs text-muted-foreground">{h.mobilePairHint(Math.round(pairing.ttl_seconds / 60))}</span>
        <span className="break-all font-mono text-xs">{pairing.url}</span>
      </div>
    </div>
  )
}

function MobileTab({ h }: { h: DitingHubTranslations }) {
  const [status, setStatus] = useState<DitingMobileStatus | null>(null)
  const [pairing, setPairing] = useState<DitingMobilePairing | null>(null)
  const [unavailable, setUnavailable] = useState(false)
  const [busy, setBusy] = useState(false)

  const refresh = useCallback(() => {
    getDitingMobileStatus()
      .then(next => {
        setStatus(next)
        setUnavailable(false)
      })
      .catch(() => setUnavailable(true))
  }, [])

  useEffect(() => {
    refresh()
    // 配对窗口里手机扫码后，设备列表要自己出现——轻量轮询状态。
    const timer = window.setInterval(refresh, 5_000)

    return () => window.clearInterval(timer)
  }, [refresh])

  const run = (task: () => Promise<unknown>) => {
    setBusy(true)
    task()
      .catch(err => notifyError(err, h.mobileFailed))
      .finally(() => {
        setBusy(false)
        refresh()
      })
  }

  if (unavailable) {
    return <p className="text-sm text-muted-foreground">{h.mobileUnavailable}</p>
  }

  const devices = (status?.devices ?? []).filter(d => !d.revoked)

  return (
    <div className="grid gap-4">
      <p className="text-sm text-muted-foreground">{h.mobileIntro}</p>
      <div className="flex flex-wrap items-center gap-2">
        <Pill tone={status?.running ? 'success' : 'muted'}>
          {status?.running && status.port ? h.mobileRunning(status.port) : h.mobileStopped}
        </Pill>
        {status?.running ? (
          <Button disabled={busy} onClick={() => run(stopDitingMobile)} size="sm" type="button" variant="outline">
            {h.mobileStop}
          </Button>
        ) : (
          <Button disabled={busy} onClick={() => run(startDitingMobile)} size="sm" type="button" variant="outline">
            {h.mobileStart}
          </Button>
        )}
        <Button
          disabled={busy}
          onClick={() => run(() => pairDitingMobile().then(setPairing))}
          size="sm"
          type="button"
        >
          <QrCode className="size-4" />
          {h.mobilePair}
        </Button>
      </div>
      {pairing ? <PairingQr h={h} pairing={pairing} /> : null}
      {status?.running && status.urls.length > 0 ? (
        <div className="grid gap-1 text-sm">
          <span className="text-xs text-muted-foreground">{h.mobileUrls}</span>
          {status.urls.map(url => (
            <span className="font-mono text-xs" key={url}>
              {url}
            </span>
          ))}
        </div>
      ) : null}
      <SettingsSection icon={Ear} title={h.mobileDevices}>
        {devices.length === 0 ? (
          <p className="text-xs text-muted-foreground">{h.mobileNoDevices}</p>
        ) : (
          <ul className="grid gap-1.5" data-testid="diting-hub-devices">
            {devices.map(device => (
              <li className="flex items-center gap-2 text-sm" key={device.device_id}>
                <span className="min-w-0 flex-1 truncate">{device.name || device.device_id}</span>
                {device.last_seen ? (
                  <span className="text-xs text-muted-foreground">
                    {h.mobileLastSeen(fmtDayTime.format(device.last_seen * 1000))}
                  </span>
                ) : null}
                <Button
                  aria-label={`${h.mobileRevoke} ${device.name}`}
                  disabled={busy}
                  onClick={() => run(() => revokeDitingMobileDevice(device.device_id))}
                  size="xs"
                  type="button"
                  variant="ghost"
                >
                  <X className="size-3.5" />
                  {h.mobileRevoke}
                </Button>
              </li>
            ))}
          </ul>
        )}
      </SettingsSection>
      <p className="text-xs text-muted-foreground">{h.mobileSafety}</p>
    </div>
  )
}

export function DitingHubView(props: React.ComponentProps<'section'>) {
  const { t } = useI18n()
  const h = t.ditingHub
  const [tab, setTab] = useRouteEnumParam<HubTab>('tab', HUB_TABS, 'model')

  const tabs = [
    { id: 'model', label: h.tabModel },
    { id: 'memory', label: h.tabMemory },
    { id: 'mobile', label: h.tabMobile }
  ]

  return (
    <PageSearchShell
      {...props}
      activeTab={tab}
      data-testid="diting-hub"
      onTabChange={id => setTab(id as HubTab)}
      searchHidden
      tabs={tabs}
    >
      <div className="h-full overflow-y-auto [scrollbar-gutter:stable]">
        <div className="mx-auto grid max-w-3xl gap-4 px-6 pb-10 pt-2">
          {tab === 'model' ? <ModelTab h={h} /> : null}
          {tab === 'memory' ? (
            <>
              <p className="text-sm text-muted-foreground">{h.memoryIntro}</p>
              <DitingMemoryPanel />
            </>
          ) : null}
          {tab === 'mobile' ? <MobileTab h={h} /> : null}
        </div>
      </div>
    </PageSearchShell>
  )
}
