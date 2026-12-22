// #373: the session reader. Bubbles by role, thinking and tool calls folded, images only when the page may show them.
import { expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";
import { imagesIn, safeImage, turnShape, withoutImages, type Turn } from "../src/reader";

(globalThis as unknown as { document?: unknown }).document ??= { querySelector: () => null };
const { Turns } = await import("../src/components/Reader");

const T = (role: string, kind: string, text: string, name?: string): Turn => ({ role, kind, text, name, ts: "2026-12-21T10:00:00Z" });
const PNG = "data:image/png;base64,iVBORw0KGgo=";

test("the shape of a turn comes from its kind, then its role", () => {
  expect(turnShape({ role: "user", kind: "text" })).toBe("user");
  expect(turnShape({ role: "assistant", kind: "text" })).toBe("assistant");
  expect(turnShape({ role: "thinking", kind: "thinking" })).toBe("thinking");
  expect(turnShape({ role: "tool", kind: "call" })).toBe("tool");
});

test("people are bubbles; thinking and tool calls are closed folds", () => {
  const html = renderToStaticMarkup(<Turns turns={[T("user", "text", "build it"), T("thinking", "thinking", "plan A"), T("tool", "call", "pytest", "Bash"), T("assistant", "text", "done")]} />);
  expect(html.match(/data-role="user"/g)?.length).toBe(1);
  expect(html.match(/data-role="assistant"/g)?.length).toBe(1);
  expect(html).toMatch(/<details[^>]*data-fold="thinking"/);
  expect(html).toMatch(/<details[^>]*data-fold="tool"/);
  expect(html).not.toMatch(/<details[^>]* open/);
  expect(html).toContain("Tool · Bash");
  expect(html.indexOf("build it")).toBeLessThan(html.indexOf("plan A"));
  expect(html.indexOf("pytest")).toBeLessThan(html.indexOf("done"));
});

test("an image shows only from a data URL or this origin, never a remote URL", () => {
  expect(safeImage(PNG)).toBe(PNG);
  expect(safeImage("/api/artifact?id=x")).toBe("/api/artifact?id=x");
  expect(safeImage("https://hub.ts.net:8795/api/artifact?id=a", "https://hub.ts.net:8795")).toBe("https://hub.ts.net:8795/api/artifact?id=a");
  for (const bad of ["https://evil.example/p.png", "http://x/y.png", "//evil.example/p.png", "/\\evil.example", "/tmp/x/1.png", "https://hub.ts.net:8795/other.png", "data:text/html;base64,PGI+", "data:image/svg+xml;base64,PHN2Zz4=",
    "javascript:alert(1)", "/tmp/x/1.png".replace("/tmp", "file:///tmp"), "relative.png"])
    expect(safeImage(bad, "https://hub.ts.net:8795")).toBeNull();
});

test("images are drawn from a turn's markdown and its [Image: source:] line; the rest are counted", () => {
  const text = `look\n![shot](${PNG})\n![pixel](https://evil.example/t.png)\n[Image: source: /tmp/x/1.png]`;
  const { shown, skipped } = imagesIn(text);
  expect(shown).toEqual([{ url: PNG, alt: "shot" }]);
  expect(skipped).toBe(2);   // the remote URL, and the local file /tmp/x/1.png the hub never served
  expect(withoutImages(text)).toBe("look");
});

test("the rendered bubble has an <img> for a data URL and none for a remote one", () => {
  const html = renderToStaticMarkup(<Turns turns={[T("user", "text", `see ![a](${PNG}) and ![b](https://evil.example/t.png)`)]} />);
  expect(html.match(/<img /g)?.length).toBe(1);
  expect(html).toContain(`src="${PNG}"`);
  expect(html).not.toContain("evil.example");
  expect(html).toContain("1 image not shown");
});

test("a turn with no images is shown as it is", () => {
  const html = renderToStaticMarkup(<Turns turns={[T("assistant", "text", "plain **words**")]} />);
  expect(html).not.toContain("<img");
  expect(html).toContain("<strong");
});
