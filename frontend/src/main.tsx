import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { SpeechToTextProvider } from "./stt";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <SpeechToTextProvider>
        <App />
      </SpeechToTextProvider>
    </BrowserRouter>
  </StrictMode>,
);
