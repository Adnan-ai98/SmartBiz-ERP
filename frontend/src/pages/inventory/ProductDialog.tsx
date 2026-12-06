import { useState, type FormEvent } from 'react'
import { Field } from '@/components/forms/Field'
import { ErrorAlert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input, Select } from '@/components/ui/input'
import { useTaxRates } from '@/features/finance/api'
import {
  PRODUCT_TYPES,
  STOCK_CHANGED,
  useCategories,
  useUnits,
  type Product,
} from '@/features/inventory/api'
import { api } from '@/lib/api'
import { fieldError } from '@/lib/errors'
import { keepOpenOnError, useInvalidatingMutation } from '@/lib/mutation'

type Form = Pick<
  Product,
  | 'sku'
  | 'name'
  | 'description'
  | 'product_type'
  | 'uom'
  | 'sale_price'
  | 'standard_cost'
  | 'reorder_level'
  | 'reorder_quantity'
  | 'barcode'
> & { category: string; default_tax_rate: string }

function initial(p?: Product, uom = ''): Form {
  return {
    sku: p?.sku ?? '',
    name: p?.name ?? '',
    description: p?.description ?? '',
    product_type: p?.product_type ?? 'stock',
    uom: p?.uom ?? uom,
    category: p?.category ?? '',
    default_tax_rate: p?.default_tax_rate ?? '',
    sale_price: p?.sale_price ?? '0',
    standard_cost: p?.standard_cost ?? '0',
    reorder_level: p?.reorder_level ?? '0',
    reorder_quantity: p?.reorder_quantity ?? '0',
    barcode: p?.barcode ?? '',
  }
}

/** Create or edit a product. Rendered only while open, so state resets each time. */
export function ProductDialog({
  product,
  onClose,
  onSaved,
}: {
  product?: Product
  onClose: () => void
  onSaved?: (p: Product) => void
}) {
  const units = useUnits()
  const categories = useCategories()
  const taxRates = useTaxRates()
  const [form, setForm] = useState<Form>(() => initial(product))
  const save = useInvalidatingMutation(
    (body: Form) =>
      product
        ? api.patch<Product>(`inventory/products/${product.id}/`, body)
        : api.post<Product>('inventory/products/', body),
    STOCK_CHANGED,
  )
  const uom = form.uom || units.data?.[0]?.id || ''
  const set = (k: keyof Form) => (e: { target: { value: string } }) =>
    setForm({ ...form, [k]: e.target.value })

  async function submit(e: FormEvent) {
    e.preventDefault()
    const p = await save.mutateAsync({
      ...form,
      uom,
      category: form.category || (null as unknown as string),
      default_tax_rate: form.default_tax_rate || (null as unknown as string),
    })
    onSaved?.(p)
    onClose()
  }

  const err = (k: string) => fieldError(save.error, k)
  return (
    <Dialog open onClose={onClose} title={product ? `Edit ${product.sku}` : 'New product'}>
      <form onSubmit={keepOpenOnError(submit)} className="space-y-4">
        <ErrorAlert error={save.error} />
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="SKU" htmlFor="p-sku" error={err('sku')}>
            <Input id="p-sku" required value={form.sku} onChange={set('sku')} />
          </Field>
          <Field label="Name" htmlFor="p-name" error={err('name')}>
            <Input id="p-name" required value={form.name} onChange={set('name')} />
          </Field>
          <Field label="Type" htmlFor="p-type" error={err('product_type')}>
            <Select id="p-type" value={form.product_type} onChange={set('product_type')}>
              {PRODUCT_TYPES.map((t) => (
                <option key={t.value} value={t.value}>
                  {t.label}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Unit" htmlFor="p-uom" error={err('uom')}>
            <Select id="p-uom" value={uom} onChange={set('uom')}>
              {units.data?.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.code} · {u.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Category" htmlFor="p-cat" error={err('category')}>
            <Select id="p-cat" value={form.category} onChange={set('category')}>
              <option value="">None</option>
              {categories.data?.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Default tax rate" htmlFor="p-tax" error={err('default_tax_rate')}>
            <Select id="p-tax" value={form.default_tax_rate} onChange={set('default_tax_rate')}>
              <option value="">None</option>
              {taxRates.data?.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Sale price" htmlFor="p-price" error={err('sale_price')}>
            <Input
              id="p-price"
              inputMode="decimal"
              value={form.sale_price}
              onChange={set('sale_price')}
            />
          </Field>
          <Field
            label="Standard cost"
            htmlFor="p-cost"
            error={err('standard_cost')}
            hint="Used only when there is no average cost yet."
          >
            <Input
              id="p-cost"
              inputMode="decimal"
              value={form.standard_cost}
              onChange={set('standard_cost')}
            />
          </Field>
          <Field label="Reorder level" htmlFor="p-rl" error={err('reorder_level')}>
            <Input
              id="p-rl"
              inputMode="decimal"
              value={form.reorder_level}
              onChange={set('reorder_level')}
            />
          </Field>
          <Field label="Reorder quantity" htmlFor="p-rq" error={err('reorder_quantity')}>
            <Input
              id="p-rq"
              inputMode="decimal"
              value={form.reorder_quantity}
              onChange={set('reorder_quantity')}
            />
          </Field>
          <Field label="Barcode" htmlFor="p-bc" error={err('barcode')}>
            <Input id="p-bc" value={form.barcode} onChange={set('barcode')} />
          </Field>
        </div>
        <Field label="Description" htmlFor="p-desc">
          <textarea
            id="p-desc"
            className="min-h-16 w-full rounded-md border border-border bg-card px-3 py-2 text-sm"
            value={form.description}
            onChange={set('description')}
          />
        </Field>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={save.isPending}>
            {product ? 'Save changes' : 'Create product'}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
