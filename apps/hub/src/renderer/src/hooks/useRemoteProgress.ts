import { useEffect, type RefObject } from 'react'
import { reportRemoteProgress, type RemoteProgress } from '@/api/client'
import { beforePageHide } from '@/lib/playbackReport'

// ADD-10: a posição de um título que veio de Jellyfin, Emby ou Plex volta para
// ele, para o "continuar assistindo" valer nos outros aplicativos do usuário.

/** Entre um aviso e outro com o vídeo andando; pausar e fechar avisam na hora. */
export const REMOTE_PROGRESS_INTERVAL_MS = 30_000

const isRemoteStream = (url: string) => url.includes('/api/addons/remote/')

/**
 * Avisa o servidor de origem do que toca em `videoRef`. `urlRef` é o endereço
 * aberto agora, que muda quando o player pede um link novo. `playbackKey` troca
 * quando o título ou a fonte troca.
 */
export function useRemoteProgress(
  videoRef: RefObject<HTMLVideoElement | null>,
  urlRef: RefObject<string>,
  playbackKey: string,
): void {
  useEffect(() => {
    const video = videoRef.current
    if (!video) return undefined
    // Ao fechar, o player já largou o vídeo: vale a última posição lida.
    let last: Pick<RemoteProgress, 'stream' | 'position' | 'duration'> | null = null
    let started = false
    let sentAt = 0

    const read = () => {
      if (!isRemoteStream(urlRef.current) || !Number.isFinite(video.duration) || video.duration <= 0) return
      last = { stream: urlRef.current, position: video.currentTime, duration: video.duration }
    }
    const send = (event: RemoteProgress['event']) => {
      if (!last) return
      sentAt = Date.now()
      void reportRemoteProgress({ ...last, event }, event === 'stop')
    }
    const onPlaying = () => {
      read()
      if (!last) return
      send(started ? 'progress' : 'start')
      started = true
    }
    const onPause = () => {
      // No fim do arquivo o navegador pausa antes de avisar que acabou.
      if (!started || video.ended) return
      read()
      send('pause')
    }
    const onTime = () => {
      read()
      if (started && !video.paused && Date.now() - sentAt >= REMOTE_PROGRESS_INTERVAL_MS) send('progress')
    }
    const stop = () => {
      if (!started) return
      started = false
      send('stop')
    }
    const onEnded = () => { read(); stop() }

    video.addEventListener('playing', onPlaying)
    video.addEventListener('pause', onPause)
    video.addEventListener('timeupdate', onTime)
    video.addEventListener('ended', onEnded)
    const unregister = beforePageHide(stop)
    return () => {
      unregister()
      stop()
      video.removeEventListener('playing', onPlaying)
      video.removeEventListener('pause', onPause)
      video.removeEventListener('timeupdate', onTime)
      video.removeEventListener('ended', onEnded)
    }
  }, [videoRef, urlRef, playbackKey])
}
