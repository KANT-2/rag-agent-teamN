import { api } from "./api.js";

export async function postSubmissionChange(path, body, onChanged, toast) {
  try {
    await api(path, { method: "POST", body });
  } catch (error) {
    if (error.status === 409) {
      toast(error.message, true);
      onChanged();
    }
    throw error;
  }
  onChanged();
}
