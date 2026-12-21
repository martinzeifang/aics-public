// #2288: Ob ein Modul in den Einstellungen abgeschaltet ist.
// Quelle ist allein `disabled_modules` aus /api/auth/profile (Suite-Konfiguration
// `modules.disabled`, #388) — dieselbe Liste, die AppLayout für das Menü liest.
export function modulAbgeschaltet(id: string, user: any): boolean {
  const aus: string[] = user?.disabled_modules || []
  return aus.includes(id)
}
