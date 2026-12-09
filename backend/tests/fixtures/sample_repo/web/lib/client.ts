import axios from "axios";

/** Base class for API clients. */
export class BaseClient {
  constructor(private baseUrl: string) {}

  protected url(path: string): string {
    return this.baseUrl + path;
  }
}

export default class ShopClient extends BaseClient {
  async loadProducts() {
    const response = await axios.get(this.url("/products"));
    return parse(response.data);
  }
}

export const parse = (data: unknown): string[] => {
  return JSON.parse(String(data));
};
