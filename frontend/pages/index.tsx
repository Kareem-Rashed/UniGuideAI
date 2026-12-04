// Entry: sends each role to its home page. Owner: Salma.
import Layout from "@/components/Layout";
import { useRouter } from "next/router";
import { useEffect } from "react";
import { homeFor, useSession } from "@/lib/client";

export default function Home() {
  const router = useRouter();
  const session = useSession();
  useEffect(() => {
    if (session) void router.replace(homeFor(session.role));
  }, [session, router]);
  return <Layout session={null} title="UniGuide AI">{null}</Layout>;
}
