import Link from "next/link";
import { Activity } from "lucide-react";
export function Logo({ href = "/" }: { href?: string }) {
  return (
    <Link href={href} className="inline-flex items-center gap-2">
      <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-zinc-900 text-white dark:bg-white dark:text-zinc-900"><Activity className="h-4.5 w-4.5" size={18} /></span>
      <span className="text-[15px] font-semibold tracking-tight">AgentOps</span>
    </Link>
  );
}
