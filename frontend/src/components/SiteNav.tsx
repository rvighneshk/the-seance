import { GRAVEYARD_HREF, UNDER_THE_HOOD_HREF } from "../router";
import { CogIcon, GithubIcon, TombstoneIcon } from "./icons";

/** Public repository. Change here if the repository moves. */
export const REPO_URL = "https://github.com/rvighneshk/the-seance";

export type NavPage = "graveyard" | "under-the-hood" | "tomb";

export function SiteNav({ current }: { current: NavPage }) {
  return (
    <nav className="site-nav" aria-label="Main">
      <ul className="site-nav__list">
        <li>
          <a href={GRAVEYARD_HREF} aria-current={current === "graveyard" ? "page" : undefined}>
            <TombstoneIcon /> Graveyard
          </a>
        </li>
        <li>
          <a href={UNDER_THE_HOOD_HREF} aria-current={current === "under-the-hood" ? "page" : undefined}>
            <CogIcon /> Under the hood
          </a>
        </li>
        <li>
          <a href={REPO_URL} rel="noopener noreferrer" target="_blank">
            <GithubIcon /> GitHub repository
          </a>
        </li>
      </ul>
    </nav>
  );
}
