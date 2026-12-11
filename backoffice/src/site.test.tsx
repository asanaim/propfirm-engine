import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { UserManager } from "oidc-client-ts";
import { AdminContext, testDataProvider } from "react-admin";
import { describe, expect, it } from "vitest";
import type { Api } from "./api";
import { BackOfficeContext } from "./context";
import { type SiteEditor, SiteEditorPage, TestimonialList } from "./Site";

const EDITOR: SiteEditor = {
  shapes: {
    maintenance: { fields: { title: 80, message: 600, image: 300 }, items: {}, max_items: 0, optional: ["image"], images: ["image"] },
  },
  sections: {},
  tokens: {},
  mode: { maintenance: false, registration_open: true },
};

describe("maintenance and registration in the website editor (rule AC17)", () => {
  it("proposes a change of mode with a reason, never the mode in force", async () => {
    const put = vi.fn<(path: string, body: unknown) => Promise<unknown>>(() => Promise.resolve({}));
    const api: Api = {
      get: <T,>() => Promise.resolve(EDITOR as T),
      post: () => Promise.reject(new Error("no")),
      put: <T,>(path: string, body?: unknown) => put(path, body) as Promise<T>,
    };
    render(
      <AdminContext dataProvider={testDataProvider()}>
        <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
          <SiteEditorPage start="maintenance" />
        </BackOfficeContext.Provider>
      </AdminContext>,
    );
    expect(await screen.findByText("Maintenance page")).toBeInTheDocument();
    expect(screen.getByText(/the path of an image on the site/)).toBeInTheDocument();
    const propose = screen.getAllByRole("button", { name: "Propose" })[0];
    if (propose === undefined) throw new Error("no propose button");
    await userEvent.click(screen.getByLabelText("Maintenance mode"));
    expect(propose).toBeDisabled(); // no reason yet
    await userEvent.type(screen.getAllByLabelText("Reason (kept with the record)")[0] as HTMLElement, "database upgrade");
    await userEvent.click(propose);
    expect(put).toHaveBeenCalledWith("/admin/site-mode", { maintenance: true, registration_open: true, reason: "database upgrade" });
  });
});

describe("the questions traders ask (rule AC07, D-15.38)", () => {
  it("starts from the site's own questions and proposes the edited list", async () => {
    const editor: SiteEditor = {
      shapes: { faq: { fields: { heading: 80 }, items: { question: 150, answer: 1000 }, max_items: 20 } },
      sections: {},
      tokens: { max_split: "90%" },
      mode: { maintenance: false, registration_open: true },
      defaults: { faq: { section: "faq", fields: { heading: "Questions traders ask" }, items: [{ question: "Is the trading real?", answer: "No." }] } },
    };
    const put = vi.fn<(path: string, body: unknown) => Promise<unknown>>(() => Promise.resolve({}));
    const api: Api = {
      get: <T,>() => Promise.resolve(editor as T),
      post: () => Promise.reject(new Error("no")),
      put: <T,>(path: string, body?: unknown) => put(path, body) as Promise<T>,
    };
    render(
      <AdminContext dataProvider={testDataProvider()}>
        <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
          <SiteEditorPage />
        </BackOfficeContext.Provider>
      </AdminContext>,
    );
    expect(await screen.findByText("Questions traders ask (FAQ, up to 20)")).toBeInTheDocument();
    expect(screen.getByDisplayValue("Is the trading real?")).toBeInTheDocument();
    expect(screen.getByText("Items (1 of 20)")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    const questions = screen.getAllByLabelText("Question");
    const answers = screen.getAllByLabelText("Answer");
    await userEvent.type(questions[1] as HTMLElement, "How much do I keep?");
    await userEvent.type(answers[1] as HTMLElement, "Up to {{max_split}.");
    expect(screen.getByText("Shows: Up to 90%.")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Reason (kept with the record)"), "launch questions");
    await userEvent.click(screen.getByRole("button", { name: "Propose" }));
    expect(put).toHaveBeenCalledWith("/admin/site/faq", {
      fields: { heading: "Questions traders ask" },
      items: [
        { question: "Is the trading real?", answer: "No." },
        { question: "How much do I keep?", answer: "Up to {max_split}." },
      ],
      reason: "launch questions",
    });
  });
});

describe("the About and payouts pages (rule AC07, D-15.40)", () => {
  it("has a part of its own that starts from the site's own words", async () => {
    const editor: SiteEditor = {
      shapes: {
        about: { fields: { heading: 80, lead: 600 }, items: { title: 80, text: 1000 }, max_items: 10 },
        payouts: { fields: { heading: 80, lead: 600 }, items: { title: 80, text: 1000 }, max_items: 10 },
      },
      sections: {},
      tokens: { max_split: "80%" },
      mode: { maintenance: false, registration_open: true },
      defaults: {
        about: { section: "about", fields: { heading: "About us", lead: "We fund traders." }, items: [] },
        payouts: { section: "payouts", fields: { heading: "How payouts work", lead: "{max_split} to start." }, items: [{ title: "Who approves it", text: "Two people." }] },
      },
    };
    const api: Api = {
      get: <T,>() => Promise.resolve(editor as T),
      post: () => Promise.reject(new Error("no")),
      put: () => Promise.reject(new Error("no")),
    };
    render(
      <AdminContext dataProvider={testDataProvider()}>
        <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
          <SiteEditorPage start="pages" />
        </BackOfficeContext.Provider>
      </AdminContext>,
    );
    expect(await screen.findByText("About page (/about, up to 10 items)")).toBeInTheDocument();
    expect(screen.getByText("How payouts work page (/how-payouts-work, up to 10 items)")).toBeInTheDocument();
    expect(screen.getByDisplayValue("About us")).toBeInTheDocument();
    expect(screen.getByDisplayValue("Who approves it")).toBeInTheDocument();
    expect(screen.getByText("Shows: 80% to start.")).toBeInTheDocument();
  });
});

describe("the website screen's parts", () => {
  it("opens the part a link names, content by default", async () => {
    const { partOf } = await import("./Site");
    expect(partOf("seo")).toBe("seo");
    expect(partOf("maintenance")).toBe("maintenance");
    expect(partOf("pages")).toBe("pages");
    expect(partOf(null)).toBe("content");
    expect(partOf("nonsense")).toBe("content");
  });
  it("links each settings card to its own part", async () => {
    const { AREAS } = await import("./places");
    const path = (key: string) => AREAS.find((a) => a.key === key)?.path;
    expect([path("seo"), path("kyc"), path("maintenance"), path("website")]).toEqual(["/site?part=seo", "/site?part=kyc", "/site?part=maintenance", "/site"]);
  });
});

describe("testimonials to choose from (rule AC09)", () => {
  it("lists each with its number and marks a withdrawn one", async () => {
    const rows = [
      { id: 2, cif: "CIF00000002", quote: "Clear rules.", name: "Ada T.", country: "DE", created_at: 1, withdrawn_at: 5 },
      { id: 1, cif: "CIF00000001", quote: "Fast support.", name: "Bo K.", country: "SE", created_at: 1, withdrawn_at: null },
    ];
    const api: Api = {
      get: <T,>() => Promise.resolve(rows as T),
      post: () => Promise.reject(new Error("no")),
      put: () => Promise.reject(new Error("no")),
    };
    render(
      <AdminContext dataProvider={testDataProvider()}>
        <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
          <TestimonialList />
        </BackOfficeContext.Provider>
      </AdminContext>,
    );
    expect(await screen.findByText("No. 2")).toBeInTheDocument();
    expect(screen.getByText("Fast support.")).toBeInTheDocument();
    expect(screen.getAllByText("withdrawn")).toHaveLength(1);
  });
});

describe("images for the website (rule AC17, D-15.41)", () => {
  const SHA = "a".repeat(64);
  const ROW = {
    address: `/api/site/images/${SHA}.png`,
    sha256: SHA,
    name: "closed.png",
    mime: "image/png",
    width: 1200,
    height: 630,
    size: 48_000,
    uploaded_by: "admin-1",
    uploaded_at: 0,
    in_use: true,
  };

  it("uploads an image, gives its address and previews one already kept", async () => {
    const asked: string[] = [];
    const posted: [string, unknown][] = [];
    const api: Api = {
      get: <T,>(path: string) => {
        asked.push(path);
        if (path === "/admin/site") return Promise.resolve(EDITOR as T);
        if (path === "/admin/site-images") return Promise.resolve([ROW] as T);
        return Promise.resolve({ name: `${SHA}.png`, mime: "image/png", data: "iVBORw==" } as T);
      },
      post: <T,>(path: string, body?: unknown) => {
        posted.push([path, body]);
        return Promise.resolve({ ...ROW, sha256: "b".repeat(64), address: `/api/site/images/${"b".repeat(64)}.png`, in_use: false, new: true } as T);
      },
      put: () => Promise.reject(new Error("no")),
    };
    render(
      <AdminContext dataProvider={testDataProvider()}>
        <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
          <SiteEditorPage start="images" />
        </BackOfficeContext.Provider>
      </AdminContext>,
    );
    expect(await screen.findByText("closed.png")).toBeInTheDocument();
    expect(screen.getByText("on the site")).toBeInTheDocument();
    expect(screen.getByText(ROW.address)).toBeInTheDocument();
    expect(screen.getByText(/PNG, JPEG or WebP, at most 2 MB\./)).toBeInTheDocument();

    await userEvent.upload(screen.getByLabelText("Image file"), new File([new Uint8Array([0x89, 0x50, 0x4e, 0x47])], "hero.png", { type: "image/png" }));
    expect(posted).toEqual([["/admin/site-images", { name: "hero.png", data: "iVBORw==" }]]);
    expect(await screen.findByText(/Uploaded\. Its address is \/api\/site\/images\/b{64}\.png/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Preview" }));
    const img = await screen.findByAltText("closed.png");
    expect(img).toHaveAttribute("src", "data:image/png;base64,iVBORw==");
    expect(asked).toContain(`/admin/site-images/${SHA}.png`);
  });

  it("refuses a file that is not a PNG, JPEG or WebP before sending it", async () => {
    const post = vi.fn(() => Promise.resolve({}));
    const api: Api = {
      get: <T,>(path: string) => Promise.resolve((path === "/admin/site" ? EDITOR : []) as T),
      post: <T,>() => post() as Promise<T>,
      put: () => Promise.reject(new Error("no")),
    };
    render(
      <AdminContext dataProvider={testDataProvider()}>
        <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
          <SiteEditorPage start="images" />
        </BackOfficeContext.Provider>
      </AdminContext>,
    );
    expect(await screen.findByText("No images uploaded yet.")).toBeInTheDocument();
    const svg = new File(["<svg/>"], "logo.svg", { type: "image/svg+xml" });
    await userEvent.setup({ applyAccept: false }).upload(screen.getByLabelText("Image file"), svg);
    expect(await screen.findByText("Upload a PNG, JPEG or WebP image. SVG is not taken.")).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
  });
});
