import React, { createContext, useCallback, useContext, useEffect, useState } from 'react'
import {
  type DailyShutdownInfo,
  fetchSystemStatus,
  subscribeDailyShutdown,
} from './api'

interface ShutdownContextValue {
  shutdownInfo: DailyShutdownInfo | null
  checking: boolean
  recheckStatus: () => Promise<boolean>
}

const ShutdownContext = createContext<ShutdownContextValue | null>(null)

export function SystemShutdownProvider({
  children,
}: {
  children: React.ReactNode
}): React.ReactElement {
  const [shutdownInfo, setShutdownInfo] = useState<DailyShutdownInfo | null>(null)
  const [checking, setChecking] = useState<boolean>(false)

  const recheckStatus = useCallback(async (): Promise<boolean> => {
    setChecking(true)
    try {
      const status = await fetchSystemStatus()
      if (!status) {
        return shutdownInfo !== null
      }
      if (status.shutdown) {
        setShutdownInfo({
          code: 'APP_DAILY_LIMIT_REACHED',
          shutdown: true,
          reason_code: status.reason_code || 'DAILY_LIMIT_REACHED',
          message: status.message,
          detail: status.detail,
          resets_at: status.resets_at,
          retry_after_seconds: status.retry_after_seconds,
        })
        return true
      }
      setShutdownInfo(null)
      return false
    } finally {
      setChecking(false)
    }
  }, [shutdownInfo])

  useEffect(() => {
    void recheckStatus()
    return subscribeDailyShutdown((info) => {
      setShutdownInfo(info)
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  return (
    <ShutdownContext.Provider value={{ shutdownInfo, checking, recheckStatus }}>
      {children}
    </ShutdownContext.Provider>
  )
}

export function useSystemShutdown(): ShutdownContextValue {
  const ctx = useContext(ShutdownContext)
  if (!ctx) {
    throw new Error('useSystemShutdown must be used inside SystemShutdownProvider')
  }
  return ctx
}
