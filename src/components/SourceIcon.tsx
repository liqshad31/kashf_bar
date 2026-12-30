import {
  Boxes,
  FileText,
  Flame,
  Globe,
  Landmark,
  MessageCircle,
  MessagesSquare,
  Newspaper,
  Search,
  Send,
} from "lucide-react";

export type SourceKind =
  | "telegram"
  | "bale"
  | "eitaa"
  | "rubika"
  | "tavily"
  | "firecrawl"
  | "tender"
  | "news"
  | "manual"
  | "web";

export const sourceKindLabels: Record<SourceKind, string> = {
  telegram: "تلگرام",
  bale: "بله",
  eitaa: "ایتا",
  rubika: "روبیکا",
  tavily: "جستجوی وب (Tavily)",
  firecrawl: "کاوش وب (Firecrawl)",
  tender: "مناقصه",
  news: "خوراک خبری",
  manual: "ورود دستی",
  web: "وب",
};

const sourceKindIcons: Record<SourceKind, typeof Globe> = {
  telegram: Send,
  bale: MessageCircle,
  eitaa: MessagesSquare,
  rubika: Boxes,
  tavily: Search,
  firecrawl: Flame,
  tender: Landmark,
  news: Newspaper,
  manual: FileText,
  web: Globe,
};

/** Classify a source id into one of the source families. */
export function sourceKind(id: string): SourceKind {
  if (id === "manual" || id === "file") return "manual";
  if (id.startsWith("tg:")) return "telegram";
  if (id.startsWith("bale:")) return "bale";
  if (id.startsWith("eitaa:")) return "eitaa";
  if (id.startsWith("rubika:")) return "rubika";
  if (id.startsWith("web:tavily")) return "tavily";
  if (id.startsWith("web:firecrawl")) return "firecrawl";
  if (id.startsWith("web:")) return "web";
  if (id.startsWith("tender:")) return "tender";
  if (id === "mehr" || id === "times") return "news";
  return "web";
}

/** Dedicated icon for each source family (platform, web tool, tender, news). */
export function SourceIcon({
  id,
  size = 11,
}: {
  id: string;
  size?: number;
}) {
  const kind = sourceKind(id);
  const Icon = sourceKindIcons[kind];
  const label = sourceKindLabels[kind];
  return (
    <span
      className={`source-icon source-icon-${kind}`}
      title={label}
      aria-label={label}
      role="img"
    >
      <Icon size={size} aria-hidden="true" />
    </span>
  );
}
