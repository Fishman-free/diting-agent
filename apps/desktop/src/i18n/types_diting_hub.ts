// 谛听中心（/diting）：把「模型与 API」「画像与记忆」「手机同步」三个高频入口
// 从设置深处提到侧栏一级页面（`Translations.ditingHub`）。
export interface DitingHubTranslations {
  navLabel: string
  pageTitle: string
  tabModel: string
  tabMemory: string
  tabMobile: string
  modelIntro: string
  currentModel: string
  currentModelUnknown: string
  endpointsTitle: string
  endpointsIntro: string
  moreSettings: string
  memoryIntro: string
  mobileIntro: string
  mobileStopped: string
  mobileRunning: (port: number) => string
  mobileStart: string
  mobileStop: string
  mobilePair: string
  mobilePairHint: (minutes: number) => string
  mobileUrls: string
  mobileDevices: string
  mobileNoDevices: string
  mobileRevoke: string
  mobileLastSeen: (when: string) => string
  mobileFailed: string
  mobileUnavailable: string
  mobileSafety: string
}
