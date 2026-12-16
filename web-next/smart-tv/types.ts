export type Offer = {
  provider_id: number;
  kind: string;
  quality?: string;
  audio?: string[];
  subtitles?: string[];
};

export type Title = {
  id: string;
  title: string;
  year: number | null;
  runtime?: number | null;
  overview: string;
  poster: string;
  genres: string[];
  cast?: string[];
  characters?: Record<string, string>;
  roles?: Record<string, { rating: number; character?: string }>;
  vote: number;
  rating: number | null;
  watched: boolean;
  watchlist: boolean;
  available: boolean;
  offers: Offer[];
  reason?: string;
};

export type Edit = Partial<Pick<Title, "rating" | "watched" | "watchlist">> | { actor: string; rating: number | null };
export type Library = {
  configured: boolean;
  paused?: boolean;
  providers: { id: number; name: string }[];
  subscriptions: number[];
  catalog: Title[];
  cursor?: number | null;
  recommendations: Title[];
  new: Title[];
  history: Title[];
  watchlist: Title[];
  stale: boolean;
  scene_available: boolean;
  updating: boolean;
  import_result?: { matched: number; unmatched: string[]; total: number; failed: boolean };
};

export const sections = ["recommendations", "new", "watchlist", "history", "catalog", "settings"] as const;
export type Section = (typeof sections)[number];
export const field = "min-h-11 min-w-0 rounded-xl border border-theme bg-theme-overlay-strong px-3 text-theme-primary";
