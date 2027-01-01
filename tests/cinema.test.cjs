const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

function buildFixtureDb() {
  const imageCommitBd = "c27439014d11262c4202062954b3702666671f74";
  const imageCommitMi = "e0ccfec27981e982d8e34313f087eaec71bf39e7";
  const imageCommitMil = "b97149963903940b737787000495c8b90828b647";
  const imageCommitZen = "ee449fb1f906ff64304ad5ad7676dceb0a9c6862";
  const imageCommitFf = "76128e4db3178ad74f1283062d0c6c6923a22fc";
  const imageCommitDv = "9752fa9dc11c5536c24ae683f869c2e058a823d3";
  const digest =
    "sha256:28e90942a9d721084c874883079ab386fa65d9e3ab9b6e8b15cfbb40b38a0314";

  const sharedTools = {
    bdinfo: {
      version: "0.8.0.1",
      repo: "UniqProject/BDInfo",
      branch: "dev",
      commit: imageCommitBd,
    },
    mediainfo: {
      version: "26.12",
      repo: "MediaArea/MediaInfo",
      branch: "master",
      commit: imageCommitMi,
    },
    mediainfolib: {
      version: "26.12",
      repo: "MediaArea/MediaInfoLib",
      branch: "master",
      commit: imageCommitMil,
    },
    zenlib: {
      version: "0.4.42",
      repo: "MediaArea/ZenLib",
      branch: "master",
      commit: imageCommitZen,
    },
    ffmpeg: {
      version: "git-2026-12-31-76128e4",
      repo: "FFmpeg/FFmpeg",
      branch: "master",
      commit: imageCommitFf,
    },
    ffprobe: {
      version: "git-2026-12-31-76128e4",
      repo: "FFmpeg/FFmpeg",
      branch: "master",
      commit: imageCommitFf,
    },
    dovi_tool: {
      version: "dovi_tool 9752fa9",
      repo: "quietvoid/dovi_tool",
      branch: "main",
      commit: imageCommitDv,
    },
  };

  return {
    artRoot: "https://example.test/art/",
    extra: [],
    scans: [
      {
        id: "scan-1",
        pid: "318177",
        key: "318177",
        kind: "Back cover",
        preview: "covers/318177_back.webp",
        full: "covers/318177_back.webp",
      },
    ],
    products: {
      "318177": {
        id: "318177",
        title: "Now You See Me 4K Blu-ray",
        url: "https://www.blu-ray.com/movies/Now-You-See-Me-4K-Blu-ray/318177/",
        market: "FR",
        listing_date: "2022-07-27",
        edition: "4K Ultra HD",
        identifiers: { ean: "3475001063410", gtin: "3475001063410" },
        primary: ["movie/75656"],
        related: [],
        photos: ["scan-1"],
      },
      "294834": {
        id: "294834",
        title: "Magician Box Set 4K Blu-ray",
        url: "https://www.blu-ray.com/movies/Magician-Box-4K-Blu-ray/294834/",
        market: "FR",
        listing_date: "2022-07-27",
        edition: "Limited Box Set",
        identifiers: { ean: "3475001063499", gtin: "3475001063499" },
        components: ["318177"],
        primary: [],
        related: [],
        photos: [],
      },
    },
    films: [
      {
        key: "movie/75656",
        media_key: "movie/75656",
        media_type: "movie",
        tmdb_id: "75656",
        imdb_id: "tt1670345",
        movie_title: "Now You See Me",
        release_date: "2013-05-29",
        bluray_release_date: "2022-07-27",
        film_studio: "Summit Entertainment",
        studio: "M6 Vidéo",
        audio_formats: ["TrueHD Atmos"],
        pid: "318177",
        pic: "75656.jpg",
        rating: { imdb: 7.2 },
        bluray_url:
          "https://www.blu-ray.com/movies/Now-You-See-Me-4K-Blu-ray/318177/",
        source_url: "https://github.com/Appz4Fun/DV-P7-FEL/issues/152",
        fel_evidence: {
          source_url: "https://github.com/Appz4Fun/DV-P7-FEL/issues/152",
          quote: "165,944 Profile 7 FEL frames verified",
          evidence_type: "maintainer-attestation",
        },
        evidence: {},
        analysis: {
          schema_version: 1,
          identity: "movie/75656",
          input_name: "Now.You.See.Me.2013.mkv",
          input_kind: "mkv",
          analyzed_at: "2026-12-31T21:15:00Z",
          note: "Full theatrical remux verified via DV-Analyzer.",
          provenance: {
            image: "xbmc4lyfe/dv-analyzer",
            image_tag: "2026-12-31-nightly",
            image_digest: digest,
            built_at: "2026-12-31T20:54:43Z",
            arch: "x86_64",
            tools: sharedTools,
          },
          ffprobe: {
            available: true,
            raw: "FFPROBE_RAW_LINE <script>alert(1)</script>\nformat_name=matroska",
          },
          mediainfo: {
            available: true,
            raw: "MEDIAINFO_RAW_LINE\nFormat : Matroska",
          },
          bdinfo: {
            available: false,
            raw: "",
            note: "BDInfo applies to Blu-ray Disc (ISO/BDMV) structures; analyzed input is mkv.",
          },
          dovi_tool: {
            status: "ok",
            total_rpus: 165944,
            fel_frames: 165944,
            mel_frames: 0,
            residuals_enabled_frames: 165944,
            hevc_sha256: "hevc123",
            rpu_sha256: "rpu123",
            el_sha256: "<img src=x onerror=alert(2)>",
            rpu_summary_raw: "Summary:\n  Frames: 165944\n  Profile: 7 (FEL)",
            residual_check: {
              decoded_frames: 165944,
              non_neutral_frames: 165727,
              neutral_frames: 217,
              neutral_sample_value: "<script>alert(3)</script>",
            },
          },
        },
      },
      {
        key: "movie/411",
        media_key: "movie/411",
        media_type: "movie",
        tmdb_id: "411",
        movie_title: "Narnia",
        release_date: "2005-12-08",
        bluray_release_date: "2022-07-27",
        film_studio: "Walt Disney",
        studio: "Disney",
        audio_formats: ["DTS-HD MA"],
        pic: "411.jpg",
        rating: { imdb: 6.9 },
        fel_evidence: { quote: "BDInfo FEL", evidence_type: "fel-list" },
        evidence: {
          kbps: 6200,
          report:
            "BDInfo: 0.7.5.5\nPLAYLIST REPORT:\n00001.MPLS\n* MPEG-H HEVC Video 6200 kbps 1080p / Dolby Vision",
          url: "https://example.test/bdinfo",
        },
      },
    ],
  };
}

function createHarness(initialHash = "#cinema") {
  const listeners = {};
  const makeEl = (id = "") => {
    const attrs = {};
    let currentHtml = "";
    const el = {
      id,
      innerHTML: "",
      value: "",
      className: "",
      dataset: {},
      style: { setProperty() {} },
      scrollTop: 0,
      scrollLeft: 0,
      clientWidth: 1000,
      offsetLeft: 0,
      offsetWidth: 100,
      open: false,
      src: "",
      parentElement: { clientWidth: 1000, scrollLeft: 0 },
      close() {
        this.open = false;
      },
      showModal() {
        this.open = true;
      },
      setAttribute(k, v) {
        attrs[k] = String(v);
      },
      getAttribute(k) {
        return attrs[k];
      },
      focus() {},
      scrollTo() {},
      addEventListener(name, fn) {
        (listeners[`${id}:${name}`] ??= []).push(fn);
      },
      querySelector(sel) {
        if (sel === '[data-action="close"]') return { focus() {} };
        return makeEl(sel);
      },
      querySelectorAll() {
        return [];
      },
      get innerHTMLValue() {
        return currentHtml;
      },
    };
    Object.defineProperty(el, "innerHTML", {
      get() {
        return currentHtml;
      },
      set(val) {
        currentHtml = String(val);
      },
    });
    return el;
  };

  const els = {
    "#content": makeEl("content"),
    "#detail": makeEl("detail"),
    "#search": makeEl("search"),
    "#views": makeEl("views"),
    "#theme": makeEl("theme"),
    ".logo img": makeEl("logo-img"),
    "nav [aria-current]": makeEl("nav-tab"),
  };

  const location = { hash: initialHash };
  const history = {
    state: null,
    replaceState(s, _t, u) {
      this.state = s;
      location.hash = u;
    },
    pushState(s, _t, u) {
      this.state = s;
      location.hash = u;
    },
    go() {},
    back() {},
  };

  const document = {
    documentElement: { dataset: {} },
    body: {
      dataset: {},
      classList: { add() {}, remove() {} },
    },
    title: "",
    activeElement: null,
    querySelector(sel) {
      if (els[sel]) return els[sel];
      return null;
    },
    querySelectorAll() {
      return [];
    },
    getElementById(id) {
      return els[`#${id}`] || null;
    },
    addEventListener(name, fn) {
      (listeners[`doc:${name}`] ??= []).push(fn);
    },
  };

  const windowObj = {
    scrollTo() {},
    addEventListener(name, fn) {
      (listeners[`win:${name}`] ??= []).push(fn);
    },
  };

  const script = fs.readFileSync(require.resolve("../src/av.js"), "utf8") + fs.readFileSync(require.resolve("../src/cinema/app.js"), "utf8");
  const context = {
    DB: buildFixtureDb(),
    document,
    window: windowObj,
    location,
    history,
    URLSearchParams,
    navigator: {},
    setTimeout,
  };
  vm.runInNewContext(script + "\nthis._exports = { pop, render, modes, fDetail, show, renderTechLab };", context);
  return { ...context._exports, els, location, listeners };
}

function assertNoNestedButtons(html, viewName) {
  let depth = 0;
  const tagRe = /<\/?button\b[^>]*>/gi;
  let match;
  while ((match = tagRe.exec(html)) !== null) {
    if (match[0].startsWith("</")) {
      depth = Math.max(0, depth - 1);
    } else {
      assert.equal(depth, 0, `Nested <button> detected in view ${viewName}`);
      depth += 1;
    }
  }
}

test("all 10 views render without nested buttons and expose raw tool triggers", () => {
  const app = createHarness("#cinema");
  const viewNames = [
    "cinema",
    "ledger",
    "wall",
    "calendar",
    "collections",
    "retail",
    "signal",
    "atlas",
    "gallery",
    "compare",
  ];
  assert.deepEqual([...app.modes], viewNames);

  for (const name of viewNames) {
    app.location.hash = `#${name}`;
    app.pop();
    const html = app.els["#content"].innerHTML;
    assertNoNestedButtons(html, name);
    for (const tab of ["ffprobe", "mediainfo", "bdinfo", "provenance"]) {
      assert.ok(
        html.includes(`data-tab="${tab}"`) ||
          html.includes(`data-techtab="${tab}"`),
        `${name} missing ${tab} trigger`,
      );
    }
  }
});

test("signal and compare views inline raw ffprobe, mediainfo, bdinfo, image, and git commits", () => {
  const app = createHarness("#signal");
  const signalHtml = app.els["#content"].innerHTML;
  assert.ok(signalHtml.includes("FFPROBE_RAW_LINE"));
  assert.ok(signalHtml.includes("&lt;script&gt;alert(1)&lt;/script&gt;"));
  assert.ok(!signalHtml.includes("<script>alert(1)</script>"));
  assert.ok(signalHtml.includes("MEDIAINFO_RAW_LINE"));
  assert.ok(signalHtml.includes("165,727 non-neutral"));
  assert.ok(signalHtml.includes("xbmc4lyfe/dv-analyzer:2026-12-31-nightly"));
  assert.ok(
    signalHtml.includes(
      "https://github.com/FFmpeg/FFmpeg/commit/76128e4db3178ad74f1283062d0c6c6923a22fc",
    ),
  );
  assert.ok(
    signalHtml.includes(
      "https://github.com/UniqProject/BDInfo/commit/c27439014d11262c4202062954b3702666671f74",
    ),
  );

  app.location.hash = "#compare";
  app.pop();
  const compareHtml = app.els["#content"].innerHTML;
  assert.ok(compareHtml.includes('class="techlab"'));
  assert.ok(compareHtml.includes("FFPROBE_RAW_LINE"));
  assert.ok(compareHtml.includes("MEDIAINFO_RAW_LINE"));
  assert.ok(compareHtml.includes("&lt;img src=x onerror=alert(2)&gt;"));
  assert.ok(compareHtml.includes("&lt;script&gt;alert(3)&lt;/script&gt;"));
  assert.ok(!compareHtml.includes("<img src=x onerror=alert(2)>"));
  assert.ok(!compareHtml.includes("<script>alert(3)</script>"));
});

test("searching provenance tag matches retail and collections, and legacy BDInfo keeps legacy attribution", () => {
  const app = createHarness("#retail");
  app.els["#search"].value = "2026-12-31-nightly";
  app.render();
  assert.ok(app.els["#content"].innerHTML.includes("Now You See Me"));
  assert.ok(app.els["#content"].innerHTML.includes("318177"));

  app.location.hash = "#collections";
  app.pop();
  app.els["#search"].value = "2026-12-31-nightly";
  app.render();
  assert.ok(app.els["#content"].innerHTML.includes("Magician Box Set"));

  // Coexisting MKV analysis + legacy BDInfo report attributes the BDInfo panel to the legacy report.
  const hybridHtml = app.renderTechLab({
    key: "movie/99",
    media_type: "movie",
    movie_title: "Hybrid Report Film",
    evidence: {
      kbps: 5000,
      report: "BDInfo: 0.7.5.5\n1080p / Dolby Vision",
      url: "https://example.test/legacy",
    },
    analysis: {
      input_name: "film.mkv",
      input_kind: "mkv",
      provenance: {
        image: "xbmc4lyfe/dv-analyzer",
        image_tag: "2026-12-31-nightly",
        tools: {
          bdinfo: {
            version: "0.8.0.1",
            repo: "UniqProject/BDInfo",
            branch: "dev",
            commit: "c27439014d11262c4202062954b3702666671f74",
          },
        },
      },
      ffprobe: { available: false, raw: "", note: "ffprobe unavailable" },
      mediainfo: { available: false, raw: "", note: "mediainfo unavailable" },
      bdinfo: { available: false, raw: "", note: "mkv input" },
    },
  });
  assert.ok(hybridHtml.includes("<code>0.7.5.5</code> · legacy report"));
  assert.ok(
    !hybridHtml
      .split('data-techpanel="bdinfo"')[1]
      .split('data-techpanel="provenance"')[0]
      .includes("0.8.0.1"),
  );
  // Unavailable ffprobe panel omits Copy raw button.
  const ffSegment = hybridHtml
    .split('data-techpanel="ffprobe"')[1]
    .split('data-techpanel="mediainfo"')[0];
  assert.ok(!ffSegment.includes("data-copy-raw"));
});

test("deep-link ?tab= opens requested raw panel and lightbox exposes tool pills", () => {
  const app = createHarness("#ledger/f/movie/75656?tab=mediainfo");
  const detailHtml = app.els["#detail"].innerHTML;
  assert.ok(detailHtml.includes('data-techtab="mediainfo" aria-selected="true"'));
  assert.ok(
    detailHtml.includes('data-techpanel="mediainfo">') &&
      !detailHtml.includes('data-techpanel="mediainfo" hidden'),
  );
  assert.ok(detailHtml.includes('data-techpanel="ffprobe" hidden'));
  assert.ok(detailHtml.includes("sha256:28e90942a9d721084c874883079ab386"));

  app.location.hash = "#gallery/img/scan-1";
  app.pop();
  const lightboxHtml = app.els["#detail"].innerHTML;
  assertNoNestedButtons(lightboxHtml, "gallery-lightbox");
  assert.ok(lightboxHtml.includes('data-tab="ffprobe"'));

  // Test in-place tab click handler toggling aria-selected and hidden state.
  const tabBtns = [
    { dataset: { techtab: "ffprobe" }, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; } },
    { dataset: { techtab: "mediainfo" }, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; } },
  ];
  const panels = [
    { dataset: { techpanel: "ffprobe" }, hidden: false },
    { dataset: { techpanel: "mediainfo" }, hidden: true },
  ];
  const lab = {
    querySelectorAll(sel) {
      return sel === "[data-techtab]" ? tabBtns : panels;
    },
  };
  const clicked = {
    dataset: { techtab: "mediainfo" },
    closest(sel) {
      return sel === "button,[data-open]" ? this : sel === ".techlab" ? lab : null;
    },
  };
  app.listeners["doc:click"][0]({ target: clicked });
  assert.equal(tabBtns[0].attrs["aria-selected"], "false");
  assert.equal(tabBtns[1].attrs["aria-selected"], "true");
  assert.equal(panels[0].hidden, true);
  assert.equal(panels[1].hidden, false);
});

test("activity requires evidence and stays specific to the disc", () => {
  const av = vm.runInNewContext(fs.readFileSync("src/av.js", "utf8") + "\nAV");
  for (const classification of ["FEL – Active", "FEL – Sparse", "FEL – Flat", "MEL", "Mixed", "Unverified"]) {
    const analysis = {input_kind: "iso", dovi_tool: {classification}};
    assert.equal(av.status({analysis}), classification);
    assert.ok(av.legend.includes(classification));
    assert.equal(av.status({analysis: {...analysis, input_kind: "mkv"}}), "Unverified");
  }
  assert.equal(av.status(null), "Unverified");
  const video = av.video({fel_confirmed: true, evidence: {report:
    "MPEG-H HEVC Video 40120 kbps 2160p / 10 bits\nHEVC Video 5000 kbps 1080p / 10 bits"}});
  assert.match(video, /Unverified.*DV P7.*FEL listed.*40\.12 Mb\/s BL.*10bit BL/);
  assert.equal(av.audio({audio_formats: ["Dolby TrueHD/Atmos 7.1", "Dolby Digital Plus Atmos 5.1", "DTS: X", "DTS HD: MA"]}),
    "TrueHD/Atmos 7.1 · DD+/Atmos 5.1 · DTS:X · DTS-HD MA");
});

test("normalized scans select the 2160p stream and ignore failed or remux evidence", () => {
  const av = vm.runInNewContext(fs.readFileSync("src/av.js", "utf8") + "\nAV");
  const analysis = {input_kind:"bdmv", ffprobe:{available:true, raw:
    "[STREAM]\ncodec_type=video\nheight=1080\nbit_rate=120000\n[/STREAM]\n"+
    "[STREAM]\ncodec_type=video\nheight=2160\npix_fmt=yuv420p10le\nbit_rate=43120000\n[/STREAM]"}};
  assert.match(av.video({analysis}), /43\.12 Mb\/s.*10bit BL/);
  analysis.bdinfo = {available:true,raw:"HEVC Video 45300 kbps 2160p / 12 bits"};
  assert.match(av.video({analysis}), /45\.30 Mb\/s BL.*12bit BL/);
  analysis.bdinfo.available = false;
  assert.match(av.video({analysis}), /43\.12 Mb\/s/);
  analysis.input_kind = "mkv";
  assert.doesNotMatch(av.video({analysis}), /Mb\/s|bit BL/);
});

test("badge colors resolve through Oxide in light and dark themes", () => {
  const css = fs.readFileSync("src/av.css","utf8");
  const oxide = fs.readFileSync("src/cinema/oxide.css","utf8");
  const badges = css.slice(css.indexOf(".dv-active"),css.indexOf(".dv-guide"));
  assert.doesNotMatch(badges, /#|rgb\(/);
  for (const token of ["patina","amber","ember","steel","sunken","muted"]) {
    assert.ok(badges.includes("var(--"+token+")"));
    assert.ok(new Set([...oxide.matchAll(new RegExp("--"+token+": (#[a-f0-9]+)", "g"))].map(m=>m[1])).size >= 2);
  }
});

test("Signal keeps full remux coverage separate from sampled disc evidence", () => {
  const av = vm.runInNewContext(fs.readFileSync("src/av.js", "utf8") + "\nAV");
  const rows = JSON.parse(fs.readFileSync("data/releases.json", "utf8"));
  const film = rows.find(f => f.movie_title === "Now You See Me");
  film.analysis = JSON.parse(fs.readFileSync("data/evidence/movie-75656.json", "utf8"));
  assert.match(av.signal(film), /100% · remux scanned · disc sample only \(954 frames\)/);
  assert.match(av.compact(film), /FEL – Active.*remux.*Audio · TrueHD/);
  for (const patch of [{rpu_sha256:""}, {total_rpus:954}, {complete_stream:false},
                       {status:"failed"}, {residual_check:{}}, {classification:"Unverified"}]) {
    const copy = structuredClone(film);
    Object.assign(copy.analysis.dovi_tool, patch);
    assert.doesNotMatch(av.signal(copy), /100%/);
    assert.equal(av.status(copy), "Unverified");
  }
  const tv = rows.find(f => f.movie_title === "Westworld: Season 1");
  tv.tv_discs = Object.entries(JSON.parse(fs.readFileSync("data/tv_disc_evidence.json","utf8")))
    .filter(([key]) => key.startsWith("tv/63247/season/1/disc/"))
    .map(([key,d]) => ({key, ...d}));
  assert.match(av.signal(tv), /100% · season/);
  tv.tv_discs[0].streams.pop();
  assert.doesNotMatch(av.signal(tv), /100%/);
});
