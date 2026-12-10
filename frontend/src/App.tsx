import { Link, NavLink, Outlet, createBrowserRouter, useLocation } from "react-router";
import { useMeta } from "./api/client";
import { longDate } from "./lib/format";
import { AboutPage } from "./pages/AboutPage";
import { AccuracyPage } from "./pages/AccuracyPage";
import { ForecastPage } from "./pages/ForecastPage";
import { HomeRedirect, MapPage } from "./pages/MapPage";

function Layout() {
  const meta = useMeta();
  const { pathname } = useLocation();
  // "Map" covers every crop's map and the district pages reached from it.
  const onMap = pathname === "/" || pathname.startsWith("/map/") || pathname.startsWith("/forecast/");
  return (
    <>
      <header className="masthead">
        <Link to="/" className="wordmark">
          Krishi<span>Cast</span>
        </Link>
        <nav aria-label="Main">
          <Link to="/" className={onMap ? "active" : undefined} aria-current={onMap ? "page" : undefined}>
            Map
          </Link>
          <NavLink to="/accuracy">Accuracy</NavLink>
          <NavLink to="/about">About</NavLink>
        </nav>
        {meta.data?.latest_as_of && (
          <span className="freshness">Weather to {longDate(meta.data.latest_as_of)}</span>
        )}
      </header>
      <main>
        <Outlet />
      </main>
      <footer>
        Forecasts from public data. Not an official forecast; see About for sources and limits.
      </footer>
    </>
  );
}

function NotFound() {
  return (
    <div className="state">
      <h1>This page doesn't exist</h1>
      <p>
        <Link to="/">Go to the forecast map</Link>
      </p>
    </div>
  );
}

// The public site lives under /<repo>/ on GitHub Pages; Vite's base sets BASE_URL.
const basename = import.meta.env.BASE_URL.replace(/\/$/, "") || "/";

export const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [
      { path: "/", element: <HomeRedirect /> },
      { path: "/map/:crop", element: <MapPage /> },
      { path: "/forecast/:crop/:districtId", element: <ForecastPage /> },
      { path: "/accuracy", element: <AccuracyPage /> },
      { path: "/about", element: <AboutPage /> },
      { path: "*", element: <NotFound /> },
    ],
  },
], { basename });
