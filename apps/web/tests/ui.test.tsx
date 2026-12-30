import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { importTone, Notice, Panel, SelectField, Tag, TextField } from "@/components/ui";

describe("TextField", () => {
  it("labels its input and passes attributes through", () => {
    render(<TextField id="email" label="Email" type="email" required placeholder="you@shop.com" />);
    const input = screen.getByLabelText("Email");
    expect(input).toHaveAttribute("type", "email");
    expect(input).toBeRequired();
    expect(input).toHaveAttribute("placeholder", "you@shop.com");
    expect(input).toHaveClass("input");
  });

  it("defaults to a text input and can hide its label visually", () => {
    render(<TextField id="q" label="Search" hideLabel />);
    expect(screen.getByLabelText("Search")).toHaveAttribute("type", "text");
    expect(screen.getByText("Search")).toHaveClass("sr-only");
  });
});

describe("SelectField", () => {
  it("accepts plain and labelled options", () => {
    render(
      <SelectField
        id="currency"
        label="Currency"
        defaultValue="USD"
        options={["INR", { value: "USD", label: "US dollar" }]}
      />
    );
    const select = screen.getByLabelText("Currency");
    expect(select).toHaveValue("USD");
    expect(screen.getByRole("option", { name: "INR" })).toHaveValue("INR");
    expect(screen.getByRole("option", { name: "US dollar" })).toHaveValue("USD");
  });
});

describe("Notice", () => {
  it("announces errors as alerts", () => {
    render(<Notice tone="error">Upload failed</Notice>);
    expect(screen.getByRole("alert")).toHaveTextContent("Upload failed");
  });

  it("announces other tones politely and shows an action", () => {
    render(
      <Notice tone="success" action={<button type="button">Undo</button>}>
        Saved
      </Notice>
    );
    expect(screen.getByRole("status")).toHaveTextContent("Saved");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Undo" })).toBeInTheDocument();
  });
});

describe("Panel", () => {
  it("renders a titled section", () => {
    render(
      <Panel title="Top products" aside={<span>Last 30 days</span>}>
        <p>Body</p>
      </Panel>
    );
    expect(screen.getByRole("heading", { level: 2, name: "Top products" })).toBeInTheDocument();
    expect(screen.getByText("Last 30 days")).toBeInTheDocument();
    expect(screen.getByText("Body")).toBeInTheDocument();
  });

  it("leaves out the header when there is no title or aside", () => {
    render(<Panel>Just content</Panel>);
    expect(screen.queryByRole("heading")).not.toBeInTheDocument();
  });
});

describe("Tag and importTone", () => {
  it("maps import statuses to tones", () => {
    expect(importTone("succeeded")).toBe("good");
    expect(importTone("awaiting_mapping")).toBe("warn");
    expect(importTone("failed")).toBe("bad");
    expect(importTone("processing")).toBe("neutral");
  });

  it("renders its label", () => {
    render(<Tag tone="bad">failed</Tag>);
    expect(screen.getByText("failed")).toHaveClass("text-crimson");
  });
});
