import { authorize, readRequest, invoke, audioResponse, responseHeaders } from "../../../lib/review-api.mjs";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const error = (status: number) => Response.json({ error: status === 401 ? "Access token rejected" : status === 429 ? "Reviewer busy; retry shortly" : "Review data unavailable" }, { status, headers: responseHeaders() });

export async function POST(request: Request) {
  const status = authorize(request);
  if (status !== 200) return error(status);
  let data;
  try { data = await readRequest(request); } catch { return error(400); }
  try {
    const result = await invoke(data, request.signal);
    return ["audio","corpus-audio","ivie-audio","licensed-review-audio","decte-audio"].includes(data.operation) ? audioResponse(result, request.headers.get("range")) :
      Response.json(result, { headers: responseHeaders() });
  } catch (err) {
    const status = (err as { status?: number }).status;
    return error(status === 403 || status === 429 ? status : 503);
  }
}
