import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { watchCatalog } from "./catalog";
import "./index.css";

watchCatalog();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
