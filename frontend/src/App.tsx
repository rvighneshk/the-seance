import { Atmosphere } from "./components/Atmosphere";
import { GRAVEYARD_HREF, useHashRoute } from "./router";
import { Graveyard } from "./views/Graveyard";
import { TombPage } from "./views/TombPage";
import { UnderTheHood } from "./views/UnderTheHood";

export function App() {
  return (
    <>
      <Atmosphere />
      <Routes />
    </>
  );
}

function Routes() {
  const route = useHashRoute();

  if (route.name === "graveyard") return <Graveyard />;
  if (route.name === "under-the-hood") return <UnderTheHood />;
  if (route.name === "tomb") return <TombPage key={route.id} id={route.id} />;

  return (
    <main id="main" className="graveyard">
      <h1 className="site-header__title">Lost in the fog</h1>
      <p className="notice">
        No such page. <a href={GRAVEYARD_HREF}>Back to the graveyard</a>
      </p>
    </main>
  );
}
