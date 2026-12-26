export type UpdateAction = 'status' | 'enable' | 'disable' | 'install' | 'release'
export interface UpdateState {
  enabled: boolean
  version?: string
  portable: boolean
  phase: 'idle' | 'installing' | 'restart' | 'error'
}
export interface UpdateBridge {
  request(action: UpdateAction): Promise<UpdateState | null>
  subscribe(listener: (state: UpdateState) => void): () => void
}
declare global {
  interface Window {
    streamworksUpdates?: UpdateBridge
  }
}
