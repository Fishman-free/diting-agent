import type { DitingHubTranslations } from './types_diting_hub'

export const enDitingHub: DitingHubTranslations = {
  navLabel: 'Diting Center',
  pageTitle: 'Diting Center',
  tabModel: 'Model & API',
  tabMemory: 'Profile & Memory',
  tabMobile: 'Phone Sync',
  modelIntro: 'Pick the model Diting uses for new sessions, or add any OpenAI/Anthropic-compatible endpoint with its base URL and API key.',
  currentModel: 'Current default',
  currentModelUnknown: 'Not set',
  endpointsTitle: 'Custom endpoints (URL / API key / model)',
  endpointsIntro: 'Add a relay or vendor endpoint once; it then appears in every model picker.',
  moreSettings: 'All model settings',
  memoryIntro: 'What Diting remembers about you. Edits save immediately and load into every new session.',
  mobileIntro:
    'Pair your phone over the local network to edit your profile, screen a link or post from any app via Share, and sync it all back to this computer.',
  mobileStopped: 'Sync service is off',
  mobileRunning: port => `Sync service running on port ${port}`,
  mobileStart: 'Start sync service',
  mobileStop: 'Stop',
  mobilePair: 'Pair a phone',
  mobilePairHint: minutes => `Scan with the phone camera on the same Wi-Fi. The code works once and expires in ${minutes} minutes.`,
  mobileUrls: 'Phone address',
  mobileDevices: 'Paired devices',
  mobileNoDevices: 'No paired devices yet.',
  mobileRevoke: 'Revoke',
  mobileLastSeen: when => `last seen ${when}`,
  mobileFailed: 'Phone sync request failed',
  mobileUnavailable: 'This backend does not provide phone sync yet — update Diting and restart the backend.',
  mobileSafety:
    'Local network only. Pairing codes are single-use; tokens are stored hashed and can be revoked any time. Profile data never feeds risk verdicts.'
}
