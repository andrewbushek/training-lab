"use client";
import { Shell } from '@/components/Shell';
import { WeeklyEnergy } from '@/components/WeeklyEnergy';
import { useLab } from '@/lib/api';
import { catalog } from '@/lib/catalog';
export default function EnergyPage(){const {data,source}=useLab('/notes',catalog.notes);return <Shell meta={data.meta} source={source}><WeeklyEnergy review /></Shell>;}
