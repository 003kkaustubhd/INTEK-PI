import { EmptyState } from "@/components/common/States";
import type { NavItem } from "@/components/layout/nav";

export function ComingSoonPage({ item }: { item: NavItem }) {
  const Icon = item.icon;
  return (
    <div className="mx-auto max-w-3xl">
      <EmptyState
        icon={<Icon className="h-8 w-8" aria-hidden />}
        title={`${item.label}: coming in a later milestone`}
        description={`${item.blurb ?? ""} Planned for ${item.milestone ?? "a later milestone"}.`.trim()}
      />
    </div>
  );
}
