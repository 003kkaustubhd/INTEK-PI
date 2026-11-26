import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/common/Button";
import { Card, CardTitle } from "@/components/common/Card";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { ErrorState, LoadingState } from "@/components/common/States";
import { useAppSettings } from "@/hooks/useBackend";
import { updateSettings } from "@/services/api";
import { toast } from "@/stores/toastStore";
import { useThemeStore, type ThemeMode } from "@/stores/themeStore";

const THEMES: { value: ThemeMode; label: string }[] = [
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
  { value: "system", label: "System" },
];

export function SettingsPage() {
  const settings = useAppSettings();
  const qc = useQueryClient();
  const { mode, setMode } = useThemeStore();

  const save = useMutation({
    mutationFn: updateSettings,
    onSuccess: (data) => {
      qc.setQueryData(["settings"], data);
      qc.invalidateQueries({ queryKey: ["overview"] });
      toast.success("Settings saved");
    },
    onError: (e) => toast.error("Could not save settings", e instanceof Error ? e.message : String(e)),
  });

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <Card>
        <CardTitle>Appearance</CardTitle>
        <div role="radiogroup" aria-label="Theme" className="flex gap-2">
          {THEMES.map((t) => (
            <Button
              key={t.value}
              role="radio"
              aria-checked={mode === t.value}
              variant={mode === t.value ? "default" : "outline"}
              size="sm"
              onClick={() => setMode(t.value)}
            >
              {t.label}
            </Button>
          ))}
        </div>
      </Card>

      <Card>
        <CardTitle>Privacy</CardTitle>
        {settings.isError ? (
          <ErrorState title="Could not load settings" message={String(settings.error)} onRetry={() => settings.refetch()} />
        ) : !settings.data ? (
          <LoadingState />
        ) : (
          <label className="flex cursor-pointer items-start gap-3">
            <input
              type="checkbox"
              className="mt-1 h-4 w-4 accent-[var(--primary)]"
              checked={settings.data.offline_mode}
              disabled={save.isPending}
              onChange={(e) => save.mutate({ offline_mode: e.target.checked })}
            />
            <span>
              <span className="block text-sm font-medium">Offline mode</span>
              <span className="block text-sm text-muted-foreground">
                Blocks all internet traffic from the app. Gmail import and cloud exports stay disabled while this is on.
                Off by default. Nothing connects to the internet until you connect an account.
              </span>
            </span>
          </label>
        )}
      </Card>

      <Card>
        <CardTitle>Interface preferences</CardTitle>
        <ConfirmDialog
          trigger={<Button variant="outline">Reset interface preferences</Button>}
          title="Reset interface preferences?"
          description="This resets the theme to follow your system. Your data and app settings are not affected."
          confirmLabel="Reset"
          onConfirm={() => {
            setMode("system");
            toast.success("Interface preferences reset");
          }}
        />
      </Card>
    </div>
  );
}
