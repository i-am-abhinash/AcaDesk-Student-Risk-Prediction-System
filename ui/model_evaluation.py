"""Display real independent holdout metrics only."""
import customtkinter as ctk
from ui.styles import COLORS,FONTS
from logic.academic_cache import CACHE_KEY
from logic.model_registry import reports

class ModelEvaluationPanel(ctk.CTkFrame):
    def __init__(self,parent,controller):
        super().__init__(parent,fg_color="transparent")
        self.controller=controller
        self.scroll=ctk.CTkScrollableFrame(self,fg_color="transparent")
        self.scroll.pack(fill="both",expand=True,padx=20,pady=20)

    def refresh(self):
        for widget in self.scroll.winfo_children():widget.destroy()
        ctk.CTkLabel(self.scroll,text="Historical outcome model evaluation",font=FONTS["h2"]).pack(anchor="w",pady=10)
        cache=(self.controller.shared_data.get("erp_config") or {}).get(CACHE_KEY)
        data=reports(getattr(cache,"model_dir",None))
        for cohort,title in (("first_year","First-year model"),("standard","Standard model")):
            card=ctk.CTkFrame(self.scroll,fg_color=COLORS["card"])
            card.pack(fill="x",pady=8)
            ctk.CTkLabel(card,text=title,font=FONTS["h3"]).pack(anchor="w",padx=15,pady=8)
            meta=data.get(cohort)
            if not meta:
                ctk.CTkLabel(card,text="No accepted real-data model. Screening is rule-based and unvalidated.",wraplength=650).pack(anchor="w",padx=15,pady=12)
                continue
            test=meta["test"];baseline=meta["baseline"]
            info=f"{meta['model']} | {meta['counts']['test']['students']} independent held-out students\nAccuracy: {test['accuracy']:.1%}   Balanced accuracy: {test['balanced_accuracy']:.1%}\nMacro F1: {test['macro_f1']:.1%}   High-risk recall: {test['high_recall']:.1%}\nBaseline macro F1: {baseline['macro_f1']:.1%}\nActual target: next-semester newly failed subjects (0 / 1 / 2+)."
            ctk.CTkLabel(card,text=info,justify="left",wraplength=650).pack(anchor="w",padx=15,pady=12)
            ctk.CTkLabel(card,text="Confusion matrix (actual rows, predicted columns: Low / Medium / High)",wraplength=650).pack(anchor="w",padx=15)
            for label,row in zip(("Low","Medium","High"),test["confusion_matrix"]):
                ctk.CTkLabel(card,text=f"{label:8}   "+"   ".join(str(v) for v in row)).pack(anchor="w",padx=15)
