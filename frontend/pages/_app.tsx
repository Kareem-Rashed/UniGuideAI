// getInitialProps here turns off static prerendering for every page, so each response is rendered
// per request and carries the per-request CSP nonce from middleware.ts (C-01).
import App, { type AppContext, type AppProps } from "next/app";
import "../styles/globals.css";

export default function UniGuideApp({ Component, pageProps }: AppProps) {
  return <Component {...pageProps} />;
}

UniGuideApp.getInitialProps = async (ctx: AppContext) => App.getInitialProps(ctx);
