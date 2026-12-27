import { Code2, Palette } from 'lucide-react';
import { Link } from 'react-router';
import { Badge } from '~/components/ui/badge';
import { SecondaryButton } from '~/components/ui/buttons';
import { getLogger } from '~/lib/logger';

const log = getLogger('AboutHero');
export function AboutHero() {
  log.debug('Rendering AboutHero component');

  return (
    <section className="relative overflow-hidden py-20 px-4">
      {/* Background Effects - matching home page */}
      <div className="absolute inset-0 [background-image:var(--brand-hero-bg)]" />
      <div className="absolute top-10 left-10 w-72 h-72 bg-(--hero-blob-1) rounded-full blur-3xl" />
      <div className="absolute bottom-10 right-10 w-96 h-96 bg-(--hero-blob-2) rounded-full blur-3xl" />

      <div className="relative max-w-4xl mx-auto text-center">
        <Badge className="mb-6 bg-success/10 text-success border-success/20 px-4 py-1">
          <Code2 className="w-3 h-3 mr-1" />
          100% Open Source
        </Badge>
        <h1 className="text-5xl md:text-6xl font-bold mb-6">
          <span className="brand-title">About DraftForge</span>
        </h1>
        <p className="text-xl text-base-content/70">
          Tournament & Guild Management for Dota 2 Communities
        </p>
        <SecondaryButton asChild className="mt-6">
          <Link to="/themes">
            <Palette />
            Browse themes
          </Link>
        </SecondaryButton>
      </div>
    </section>
  );
}
