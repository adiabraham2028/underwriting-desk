import { useMutation, useQueryClient } from "@tanstack/react-query";
import toast from "react-hot-toast";
import { classificationApi } from "./classification";
import { errorMessage } from "./client";
export function invalidateDeal(cache, id) {
  return Promise.all([
    ["classification-session", id],
    ["deal", id],
    ["flags", id],
    ["model", id],
    ["comparison", id],
    ["extractions", id],
    ["desc1-mapping", id],
    ["deals"],
    ["kb-learned"],
    ["expense-comps"]
  ].map((queryKey) => cache.invalidateQueries({ queryKey })));
}
export function useCategoryEdit(dealId, sessionId, item, scope) {
  const cache = useQueryClient();
  return useMutation({
    mutationKey: ["classification-edit", dealId],
    // SQLite serializes writes. Preserve the order of rapid keyboard edits.
    scope: { id: "edits-" + dealId },
    mutationFn: (category) => classificationApi.updateItem(dealId, sessionId, item.id, { final_category: category, scope }),
    onSuccess: async (_, category) => {
      await invalidateDeal(cache, dealId);
      toast.success(
        category ? scope === "compatible" ? "Saved for matching accounts and layouts" : "Saved for this deal only" : "Unclassified for this statement only",
        { id: "category-change" }
      );
    },
    onError: (err) => toast.error(errorMessage(err, "Category was not saved. Please try again."))
  });
}
