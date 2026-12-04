// Applies the per-request CSP nonce (set by middleware.ts) to Next's own scripts.
// The one inline script sets the saved color theme before first paint; it carries the same nonce,
// so the CSP still allows no inline script without it (C-01).
import Document, { Head, Html, Main, NextScript, type DocumentContext, type DocumentInitialProps } from "next/document";

type Props = DocumentInitialProps & { nonce?: string };

const THEME_BOOT =
  "try{var t=localStorage.getItem('ug-theme');if(t==='light'||t==='dark')document.documentElement.setAttribute('data-theme',t)}catch(e){}";

export default class AppDocument extends Document<Props> {
  static async getInitialProps(ctx: DocumentContext): Promise<Props> {
    const initial = await Document.getInitialProps(ctx);
    const header = ctx.req?.headers["x-nonce"];
    return { ...initial, nonce: typeof header === "string" ? header : undefined };
  }

  render() {
    const { nonce } = this.props;
    return (
      <Html lang="en">
        <Head nonce={nonce}>
          {nonce && <script nonce={nonce} dangerouslySetInnerHTML={{ __html: THEME_BOOT }} />}
        </Head>
        <body>
          <Main />
          <NextScript nonce={nonce} />
        </body>
      </Html>
    );
  }
}
