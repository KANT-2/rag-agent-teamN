import { useEffect, useState } from "react";

export function CopyText({text, label="기술 정보 복사"}) {
  const [message,setMessage]=useState("");
  useEffect(()=>{
    if (!message) return;
    const timer=setTimeout(()=>setMessage(""),1600);
    return ()=>clearTimeout(timer);
  },[message]);
  async function copy() {
    const raw=typeof text==="function" ? text() : text;
    const value=typeof raw==="string" ? raw : JSON.stringify(raw,null,2);
    try {
      await navigator.clipboard.writeText(value);
      setMessage("복사했어요.");
    } catch {
      setMessage("복사 권한을 확인해 주세요.");
    }
  }
  return <span className="copy-text"><button type="button" className="link-btn" onClick={copy}>{label}</button>
    <span role="status" className="small faint">{message}</span></span>;
}
