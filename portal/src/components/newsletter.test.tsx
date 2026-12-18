import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { forget } from "../lib/extensions";
import { linkToken, NewsletterForm, SubscriptionLinkPage } from "./Newsletter";

const WORDING = { on: true, wording: "Send me Pipridge news by email. One click unsubscribes.", version: "abcdef012345" };

describe("the newsletter (rule AC25)", () => {
  beforeEach(() => {
    forget();
  });

  it("sends the wording's version with the address and asks to check the inbox", async () => {
    const fetcher = fakeFetch([
      ["GET", "/subscribe", 200, WORDING],
      ["POST", "/subscribers", 202, { status: "check_email" }],
    ]);
    renderWith(<NewsletterForm />, fakeAuth({ status: "anonymous" }), fetcher);
    fireEvent.change(await screen.findByLabelText(WORDING.wording), { target: { value: "ada@example.com" } });
    fireEvent.click(screen.getByRole("button", { name: "Subscribe" }));
    expect(await screen.findByText(/Check your inbox/)).toBeInTheDocument();
    const call = fetcher.mock.calls.find(([, init]) => init?.method === "POST");
    expect(JSON.parse(call?.[1]?.body as string)).toEqual({ email: "ada@example.com", source: "footer", version: "abcdef012345" });
  });

  it("waits for the captcha when it is on and sends its token (rule AC22)", async () => {
    let solved: ((token: string) => void) | null = null;
    window.turnstile = {
      render: (_el, opts) => {
        solved = opts.callback;
        return "w1";
      },
      remove: () => undefined,
    };
    const fetcher = fakeFetch([
      ["GET", "/site/extensions", 200, { chat: null, captcha: { provider: "turnstile", public_id: "0x4AAAAAAAAAAAAAAA" }, analytics: null }],
      ["GET", "/subscribe", 200, WORDING],
      ["POST", "/subscribers", 202, { status: "check_email" }],
    ]);
    renderWith(<NewsletterForm />, fakeAuth({ status: "anonymous" }), fetcher);
    fireEvent.change(await screen.findByLabelText(WORDING.wording), { target: { value: "ada@example.com" } });
    await waitFor(() => {
      expect(solved).not.toBeNull();
    });
    expect(screen.getByRole("button", { name: "Subscribe" })).toBeDisabled();
    act(() => {
      solved?.("tok-1");
    });
    fireEvent.click(screen.getByRole("button", { name: "Subscribe" }));
    expect(await screen.findByText(/Check your inbox/)).toBeInTheDocument();
    const call = fetcher.mock.calls.find(([, init]) => init?.method === "POST");
    expect(JSON.parse(call?.[1]?.body as string)).toMatchObject({ captcha: "tok-1" });
    delete window.turnstile;
  });

  it("shows nothing when the newsletter is off", async () => {
    const fetcher = fakeFetch([["GET", "/subscribe", 200, { ...WORDING, on: false }]]);
    const { container } = renderWith(<NewsletterForm />, fakeAuth(), fetcher);
    await waitFor(() => {
      expect(fetcher).toHaveBeenCalled();
    });
    expect(container).toBeEmptyDOMElement();
  });

  it("confirms by the emailed link once the reader presses the button", async () => {
    const fetcher = fakeFetch([["POST", "/subscribers/confirm", 200, { confirmed: true }]]);
    renderWith(<SubscriptionLinkPage action="confirm" token="tok-0123456789" />, fakeAuth({ status: "anonymous" }), fetcher);
    const button = await screen.findByRole("button", { name: "Confirm my subscription" });
    expect(fetcher).not.toHaveBeenCalled(); // L20: opening the link confirms nothing
    fireEvent.click(button);
    expect(await screen.findByText("You are subscribed. Thank you.")).toBeInTheDocument();
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it("unsubscribes only on the button, never on opening the link (L20)", async () => {
    const fetcher = fakeFetch([["POST", "/subscribers/unsubscribe", 200, { unsubscribed: true }]]);
    renderWith(<SubscriptionLinkPage action="unsubscribe" token="tok-0123456789" />, fakeAuth({ status: "anonymous" }), fetcher);
    const button = await screen.findByRole("button", { name: "Unsubscribe me" });
    await new Promise((r) => setTimeout(r, 50));
    expect(fetcher).not.toHaveBeenCalled();
    fireEvent.click(button);
    expect(await screen.findByText("You are unsubscribed. No more news will be sent.")).toBeInTheDocument();
  });

  it("reads only a well formed token", () => {
    expect(linkToken("?token=abc_DEF-0123456789")).toBe("abc_DEF-0123456789");
    expect(linkToken("?token=<script>")).toBeNull();
    expect(linkToken("")).toBeNull();
  });
});
