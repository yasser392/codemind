import { memo } from "react";
import { ShopClient, parse as parseProducts } from "@/lib";

const ProductRow = memo(function ProductRow({ name }: { name: string }) {
  return <li>{name}</li>;
});

export function App() {
  const client = new ShopClient("/api");
  const names = parseProducts("[]");
  return <ul>{names.map((n) => <ProductRow key={n} name={n} />)}</ul>;
}
