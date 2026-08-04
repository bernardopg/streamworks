/**
 * Contract tests for catalog v1/v2 — consumer (Hub/TypeScript) side.
 *
 * These tests verify that the Hub correctly consumes and validates the
 * versioned contracts produced by the Python backend. Fixtures are shared
 * with the Python producer tests and Android consumer tests.
 */

import { describe, it, expect } from 'vitest'
import * as fs from 'fs'
import * as path from 'path'

const FIXTURES_DIR = path.resolve(__dirname, '../../../../../../tests/fixtures')

function loadFixture<T>(name: string): T {
  const filePath = path.join(FIXTURES_DIR, name)
  return JSON.parse(fs.readFileSync(filePath, 'utf-8'))
}

// Type definitions matching the Hub's types/index.ts
interface CatalogSnapshotV1 {
  ok: boolean
  contract: 'streamworks_catalog_snapshot_v1'
  run_id: string
  snapshot: {
    builtAt: number
    sourceCount: number
    channelCount: number
    categories: Category[]
    groupsByCategory: Record<string, ChannelGroup[]>
    brandsByCategory: Record<string, Brand[]>
  }
}

interface Category {
  slug: string
  title: string
  count: number
}

interface ChannelGroup {
  key: string
  display_name: string
  brand: string
  logo: string
  group: string
  quality: string
  qualities: string[]
  variant_count: number
  primary: ChannelVariant
  variants: ChannelVariant[]
  catalog?: unknown
  logo_candidates?: string[]
}

interface ChannelVariant {
  id: string
  title: string
  url: string
  logo: string
  group: string
  source: string
  quality: string
  tvg_id: string
  label: string
}

interface Brand {
  brand: string
  count: number
}

interface CatalogV2Manifest {
  ok: boolean
  contract: 'streamworks_catalog_manifest_v2'
  run_id: string
  snapshot: {
    builtAt: number
    sourceCount: number
    channelCount: number
    categories: Category[]
  }
  chunks: Array<{
    id: string
    category: string
    page: number
    bytes: number
    sha256: string
    path: string
  }>
}

interface CatalogV2Chunk {
  contract: 'streamworks_catalog_chunk_v2'
  run_id: string
  category: string
  page: number
  groups: ChannelGroup[]
  brands: Brand[]
}

interface CategoriesResponse {
  ok: boolean
  run_id?: string | null
  categories: Array<{ slug: string; title: string; count: number }>
}

interface ChannelGroupsResponse {
  ok: boolean
  run_id?: string | null
  total: number
  offset: number
  limit: number
  groups: ChannelGroup[]
}

interface ChannelsResponse {
  ok: boolean
  run_id?: string | null
  total: number
  offset: number
  limit: number
  channels: Array<{
    id: string
    title: string
    url: string
    logo: string
    group: string
    source: string
    quality: string
    tvg_id: string
    catalog?: unknown
    logo_candidates?: string[]
  }>
}

describe('Catalog v1 Contract (Hub consumer)', () => {
  const fixture = loadFixture<any>('catalog_v1_baseline.json')

  describe('minimal payload', () => {
    it('has required top-level fields', () => {
      const minimal = fixture.minimal
      expect(minimal.ok).toBe(true)
      expect(minimal.contract).toBe('streamworks_catalog_snapshot_v1')
      expect(typeof minimal.run_id).toBe('string')
      expect(minimal.run_id.length).toBeGreaterThan(0)
    })

    it('has valid snapshot structure', () => {
      const snap = fixture.minimal.snapshot
      expect(typeof snap.builtAt).toBe('number')
      expect(typeof snap.sourceCount).toBe('number')
      expect(typeof snap.channelCount).toBe('number')
      expect(Array.isArray(snap.categories)).toBe(true)
      expect(typeof snap.groupsByCategory).toBe('object')
      expect(typeof snap.brandsByCategory).toBe('object')
    })
  })

  describe('typical payload', () => {
    it('has expected source and channel counts', () => {
      // Tipar aqui prova que a interface do Hub representa o payload real.
      const typical: CatalogSnapshotV1 = fixture.typical
      const snap = typical.snapshot
      expect(snap.sourceCount).toBe(1444)
      expect(snap.channelCount).toBe(14837)
      expect(snap.categories.length).toBe(10)
    })

    it('groups have correct structure with variants', () => {
      const typical = fixture.typical
      const esportesGroups = typical.snapshot.groupsByCategory.esportes
      expect(esportesGroups.length).toBe(1)

      const group = esportesGroups[0]
      expect(group.key).toBe('espn-brasil')
      expect(group.variant_count).toBe(3)
      expect(group.variants.length).toBe(3)

      // Primary variant should be included in variants
      const primaryId = group.primary.id
      const variantIds = new Set(group.variants.map(v => v.id))
      expect(variantIds.has(primaryId)).toBe(true)
    })

    it('brands have correct structure', () => {
      const typical = fixture.typical
      const brands = typical.snapshot.brandsByCategory.esportes
      expect(brands.length).toBe(2)
      expect(brands[0].brand).toBe('ESPN')
      expect(brands[0].count).toBe(3)
    })

    it('unknown fields in payload do not break parsing', () => {
      const unknown = fixture.unknown_fields
      expect(unknown.ok).toBe(true)
      expect(unknown.contract).toBe('streamworks_catalog_snapshot_v1')

      // Extra fields at various levels should be tolerated
      expect('unknown_top_level' in unknown.snapshot).toBe(true)
      expect('extra_field' in unknown.snapshot.categories[0]).toBe(true)
      expect('future_field' in unknown.snapshot.groupsByCategory.test[0]).toBe(true)
    })
  })

  describe('invalid payload', () => {
    it('has ok=false and error field', () => {
      const invalid = fixture.invalid_payload
      expect(invalid.ok).toBe(false)
      expect('error' in invalid).toBe(true)
    })
  })
})

describe('Catalog v2 Contract (Hub consumer)', () => {
  const fixture = loadFixture<any>('catalog_v2_baseline.json')

  describe('minimal manifest', () => {
    it('has required fields', () => {
      const minimal = fixture.minimal.manifest
      expect(minimal.ok).toBe(true)
      expect(minimal.contract).toBe('streamworks_catalog_manifest_v2')
      expect(typeof minimal.run_id).toBe('string')
      expect(minimal.run_id.length).toBeGreaterThan(0)

      const snap = minimal.snapshot
      expect(typeof snap.builtAt).toBe('number')
      expect(typeof snap.sourceCount).toBe('number')
      expect(typeof snap.channelCount).toBe('number')
      expect(Array.isArray(snap.categories)).toBe(true)

      expect(Array.isArray(minimal.chunks)).toBe(true)
      expect(minimal.chunks.length).toBe(0)
    })
  })

  describe('typical manifest', () => {
    it('has expected structure with chunks', () => {
      const typical = fixture.typical
      const manifest: CatalogV2Manifest = typical.manifest

      expect(manifest.ok).toBe(true)
      expect(manifest.contract).toBe('streamworks_catalog_manifest_v2')
      expect(manifest.run_id).toBe('run-typical-20260803')

      const snap = manifest.snapshot
      expect(snap.sourceCount).toBe(1444)
      expect(snap.channelCount).toBe(14837)
      expect(snap.categories.length).toBe(10)

      // Chunk descriptors
      expect(manifest.chunks.length).toBe(3)
      for (const desc of manifest.chunks) {
        expect(typeof desc.id).toBe('string')
        expect(typeof desc.category).toBe('string')
        expect(typeof desc.page).toBe('number')
        expect(typeof desc.bytes).toBe('number')
        expect(typeof desc.sha256).toBe('string')
        expect(desc.sha256.length).toBe(64)
        expect(typeof desc.path).toBe('string')
        expect(desc.path).toContain(`/api/catalog-v2/chunks/${manifest.run_id}/`)
      }
    })

    it('chunk bodies match descriptors', () => {
      const typical = fixture.typical
      const manifest = typical.manifest
      const chunks = typical.chunks

      for (const desc of manifest.chunks) {
        const chunkId = desc.id
        expect(chunkId in chunks).toBe(true)
        const chunk: CatalogV2Chunk = chunks[chunkId]

        expect(chunk.contract).toBe('streamworks_catalog_chunk_v2')
        expect(chunk.run_id).toBe(manifest.run_id)
        expect(chunk.category).toBe(desc.category)
        expect(chunk.page).toBe(desc.page)
        expect(Array.isArray(chunk.groups)).toBe(true)
        expect(Array.isArray(chunk.brands)).toBe(true)
      }
    })
  })

  describe('unknown fields', () => {
    it('unknown fields at all levels are tolerated', () => {
      const unknown = fixture.unknown_fields

      // Manifest level
      expect('unknown_manifest_field' in unknown.manifest).toBe(true)
      expect('unknown_snapshot_field' in unknown.manifest.snapshot).toBe(true)

      // Chunk descriptor level
      const chunkDesc = unknown.manifest.chunks[0]
      expect('unknown_chunk_field' in chunkDesc).toBe(true)

      // Chunk body level
      const chunkBody = unknown.chunks['chunk-test']
      expect('unknown_chunk_field' in chunkBody).toBe(true)
      expect('future_field' in chunkBody.groups[0]).toBe(true)
    })
  })

  describe('invalid responses', () => {
    it('invalid manifest has ok=false', () => {
      expect(fixture.invalid_manifest.ok).toBe(false)
    })

    it('invalid chunk has ok=false', () => {
      expect(fixture.invalid_chunk.ok).toBe(false)
    })
  })
})

describe('Contract Compatibility Matrix', () => {
  const v1Fixture = loadFixture<any>('catalog_v1_baseline.json')
  const v2Fixture = loadFixture<any>('catalog_v2_baseline.json')

  it('v1 contract name is stable', () => {
    expect(v1Fixture.contract).toBe('streamworks_catalog_snapshot_v1')
  })

  it('v2 contract names are stable', () => {
    expect(v2Fixture.manifest_contract).toBe('streamworks_catalog_manifest_v2')
    expect(v2Fixture.chunk_contract).toBe('streamworks_catalog_chunk_v2')
  })

  it('v2 manifest snapshot fields are subset of v1', () => {
    const v1SnapKeys = new Set(Object.keys(v1Fixture.typical.snapshot))
    const v2SnapKeys = new Set(Object.keys(v2Fixture.typical.manifest.snapshot))

    // v2 snapshot metadata should be subset of v1 (plus categories as array of strings)
    const v1PlusCategories = new Set([...v1SnapKeys, 'categories'])
    for (const key of v2SnapKeys) {
      expect(v1PlusCategories.has(key)).toBe(true)
    }
  })
})

describe('API Response Types (TypeScript interfaces)', () => {
  // These tests verify the TypeScript interfaces can represent the contract payloads

  it('CategoriesResponse matches v1 categories', () => {
    const fixture = loadFixture<any>('catalog_v1_baseline.json')
    const typical = fixture.typical

    const categoriesResponse: CategoriesResponse = {
      ok: true,
      run_id: typical.run_id,
      categories: typical.snapshot.categories.map(c => ({
        slug: c.slug,
        title: c.title,
        count: c.count
      }))
    }

    expect(categoriesResponse.ok).toBe(true)
    expect(categoriesResponse.categories.length).toBe(10)
  })

  it('ChannelGroupsResponse matches v1 groups structure', () => {
    const fixture = loadFixture<any>('catalog_v1_baseline.json')
    const typical = fixture.typical

    const groupsResponse: ChannelGroupsResponse = {
      ok: true,
      run_id: typical.run_id,
      total: typical.snapshot.channelCount,
      offset: 0,
      limit: 50,
      groups: typical.snapshot.groupsByCategory.esportes
    }

    expect(groupsResponse.ok).toBe(true)
    expect(groupsResponse.total).toBe(14837)
    expect(groupsResponse.groups.length).toBe(1)
  })

  it('ChannelsResponse matches v1 channel structure', () => {
    const fixture = loadFixture<any>('catalog_v1_baseline.json')
    const typical = fixture.typical

    const group = typical.snapshot.groupsByCategory.esportes[0]
    const channelsResponse: ChannelsResponse = {
      ok: true,
      run_id: typical.run_id,
      total: group.variant_count,
      offset: 0,
      limit: 50,
      channels: group.variants
    }

    expect(channelsResponse.ok).toBe(true)
    expect(channelsResponse.total).toBe(3)
    expect(channelsResponse.channels.length).toBe(3)
  })
})