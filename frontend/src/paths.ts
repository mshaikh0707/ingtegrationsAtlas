/** Links between pages. */

/** The product page, under Coverage. */
export const productPath = (product: string) => `/coverage/products/${encodeURIComponent(product)}`;

/** What a link to the product page can pass as `state.from`: where its Back button goes. */
export type ProductFrom = { to: string; label: string };

/** One product's architecture on the map. */
export const productMapPath = (product: string) => `/map/${encodeURIComponent(product)}`;
