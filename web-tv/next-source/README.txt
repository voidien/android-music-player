Encore TV's new look (web-tv/next) is AIOStreams' web app with Encore's changes.

  AIOStreams: https://github.com/Viren070/AIOStreams (GNU AGPL-3.0), release v2.39.2
  Encore's changes: encore-web.diff here (fork commit 4a4747137b)

To build it: clone AIOStreams, check out v2.39.2, apply the changes (git apply encore-web.diff), then with Node 24 and
pnpm 11: pnpm install --filter "@aiostreams/web..." and in packages/web: pnpm exec rsbuild build --env-mode encore
The files land in packages/web/dist-encore, which Encore serves at /next/ from web-tv/next.
(tools/next_from_source.sh does all of that.)
