import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { api } from "../api";
import { IndiaJobShortlist } from "./IndiaJobShortlist";

it("previews one city and waits for approval before showing leads", async () => {
  const search = vi
    .spyOn(api, "searchIndiaShortlist")
    .mockResolvedValueOnce({
      approval_id: 5,
      request_count: 16,
      maximum_usd: 0.04,
    })
    .mockResolvedValueOnce({
      boards: [
        {
          name: "Naukri",
          status: "ok",
          leads: [
            {
              title: "ML Engineer",
              url: "https://www.naukri.com/jobs",
              summary: "",
            },
          ],
        },
      ],
    });
  render(<IndiaJobShortlist />);
  fireEvent.change(screen.getByRole("textbox", { name: "Search role" }), {
    target: { value: "ML Engineer" },
  });
  fireEvent.change(screen.getByRole("combobox", { name: "Search city" }), {
    target: { value: "Pune" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Review Search" }));
  const approval = await screen.findByRole("button", {
    name: "Approve & Search",
  });
  expect(search).toHaveBeenCalledTimes(1);
  fireEvent.click(approval);
  expect(
    await screen.findByRole("link", { name: "ML Engineer" }),
  ).toBeInTheDocument();
  expect(search).toHaveBeenLastCalledWith("ML Engineer", "Pune", 5);
  search.mockRestore();
});
