"use client";

import { useState } from "react";

export function Sections({
  tabs, keepMounted=false,
}: {
  keepMounted?: boolean;
  tabs: { id: string; label: string; body: React.ReactNode }[];
}) {
  const [id, setId] = useState(tabs[0]?.id ?? "");
  const current = tabs.find((tab) => tab.id === id) ?? tabs[0];
  if (!current) return null;
  return (
    <div className="sections">
      <div className="seg" role="tablist" aria-label="Page sections">
        {tabs.map((tab) => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            id={`section-tab-${tab.id}`}
            aria-controls={`section-panel-${tab.id}`}
            tabIndex={tab.id === current.id ? 0 : -1}
            onKeyDown={event=>{const index=tabs.findIndex(t=>t.id===current.id);const target=event.key==="ArrowRight"?(index+1)%tabs.length:event.key==="ArrowLeft"?(index+tabs.length-1)%tabs.length:event.key==="Home"?0:event.key==="End"?tabs.length-1:-1;if(target>=0){event.preventDefault();setId(tabs[target].id);(event.currentTarget.parentElement?.querySelectorAll("button")[target] as HTMLButtonElement)?.focus();}}}
            aria-selected={tab.id === current.id}
            className={tab.id === current.id ? "on" : undefined}
            onClick={() => setId(tab.id)}
          >
            {tab.label}
          </button>
        ))}
      </div>
      {keepMounted ? tabs.map(tab=><div key={tab.id} className="section-panel" role="tabpanel" id={`section-panel-${tab.id}`} aria-labelledby={`section-tab-${tab.id}`} hidden={tab.id!==current.id}>{tab.body}</div>) : <div className="section-panel" role="tabpanel" id={`section-panel-${current.id}`} aria-labelledby={`section-tab-${current.id}`}>{current.body}</div>}
    </div>
  );
}
