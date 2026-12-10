import { useState } from 'react';
import {
  Backpack,
  BookOpen,
  CreditCard,
  Laptop,
  Package,
  Shirt,
  Umbrella,
} from 'lucide-react';
import { resolveAssetUrl } from '../services/api';

interface ItemMediaProps {
  imageUrl: string | null | undefined;
  alt: string;
  category: string;
  className?: string;
}

function CategoryGlyph({ category }: { category: string }) {
  const cls = 'h-7 w-7 text-slate-400';
  switch (category) {
    case 'Electronics':
      return <Laptop className={cls} aria-hidden="true" />;
    case 'ID Cards & Keys':
      return <CreditCard className={cls} aria-hidden="true" />;
    case 'Bags & Backpacks':
      return <Backpack className={cls} aria-hidden="true" />;
    case 'Books & Notes':
      return <BookOpen className={cls} aria-hidden="true" />;
    case 'Clothing & Accessories':
      return <Shirt className={cls} aria-hidden="true" />;
    case 'Water Bottles & Gear':
      return <Umbrella className={cls} aria-hidden="true" />;
    default:
      return <Package className={cls} aria-hidden="true" />;
  }
}

export function ItemMedia({ imageUrl, alt, category, className = 'aspect-[4/3]' }: ItemMediaProps) {
  const [failed, setFailed] = useState(false);
  const resolved = resolveAssetUrl(imageUrl);

  if (!resolved || failed) {
    return (
      <div
        className={`flex flex-col items-center justify-center gap-2 bg-slate-100 text-center px-4 ${className}`}
        role="img"
        aria-label={alt}
      >
        <CategoryGlyph category={category} />
        <span className="text-xs font-medium text-slate-500 line-clamp-1">{category}</span>
      </div>
    );
  }

  return (
    <div className={`overflow-hidden bg-slate-100 ${className}`}>
      <img
        src={resolved}
        alt={alt}
        referrerPolicy="no-referrer"
        onError={() => setFailed(true)}
        className="h-full w-full object-cover transition-transform duration-200"
      />
    </div>
  );
}
