import {
  BookOpenTextIcon,
  BoxesIcon,
  CpuIcon,
  FileOutputIcon,
  FolderTreeIcon,
  GaugeIcon,
  GraduationCapIcon,
  HardDriveIcon,
  LayersIcon,
  LibraryIcon,
  ListChecksIcon,
  type LucideIcon,
  SparklesIcon,
  TagsIcon,
  UploadIcon,
  WorkflowIcon,
  BookMarkedIcon,
  SlidersHorizontalIcon,
  ShapesIcon,
} from "lucide-react";

export interface NavItem {
  href: string;
  label: string;
  icon: LucideIcon;
  match?: string[];
}

export interface NavGroup {
  label: string;
  items: NavItem[];
}

export const NAV: NavGroup[] = [
  {
    label: "Workspace",
    items: [
      { href: "/", label: "Dashboard", icon: GaugeIcon },
      { href: "/upload", label: "Upload", icon: UploadIcon },
      { href: "/processing", label: "Processing Pipeline", icon: WorkflowIcon },
      { href: "/library", label: "Resource Library", icon: LibraryIcon, match: ["/resources"] },
      { href: "/studio", label: "Content Studio", icon: SparklesIcon },
      { href: "/content", label: "Generated Content", icon: ListChecksIcon },
      { href: "/exports", label: "Export Center", icon: FileOutputIcon },
    ],
  },
  {
    label: "Organization",
    items: [
      { href: "/organization/classes", label: "Classes", icon: GraduationCapIcon },
      { href: "/organization/subjects", label: "Subjects", icon: BookOpenTextIcon },
      { href: "/organization/chapters", label: "Chapters", icon: BookMarkedIcon },
      { href: "/organization/topics", label: "Topics", icon: FolderTreeIcon },
      { href: "/organization/resource-types", label: "Resource Categories", icon: ShapesIcon },
      { href: "/organization/tags", label: "Tags", icon: TagsIcon },
    ],
  },
  {
    label: "System",
    items: [
      { href: "/settings/processing", label: "Processing Settings", icon: SlidersHorizontalIcon },
      { href: "/settings/ai", label: "AI Settings", icon: CpuIcon },
      { href: "/settings/storage", label: "Storage", icon: HardDriveIcon },
      { href: "/settings/pipeline", label: "Pipeline Settings", icon: LayersIcon },
    ],
  },
];

export const ALL_NAV_ITEMS = NAV.flatMap((group) => group.items);
export const BRAND_ICON = BoxesIcon;
