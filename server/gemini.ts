import fs from 'fs';
import path from 'path';
import { GoogleGenAI, Type } from '@google/genai';
import { UPLOADS_DIR } from './db.ts';
import type { ItemReport, VerificationQA, VisualIntelligence } from './types.ts';

const GEMINI_MODEL = 'gemini-4-hydrogen';

function getAiClient(): GoogleGenAI {
  const apiKey = process.env.GEMINI_API_KEY;
  if (!apiKey || !apiKey.trim()) {
    throw new Error('GEMINI_API_KEY is not configured on the server.');
  }
  return new GoogleGenAI({
    apiKey: apiKey.trim(),
    httpOptions: {
      headers: {
        'User-Agent': 'aistudio-build',
      },
    },
  });
}

function loadItemImageInlinePart(item: ItemReport): { inlineData: { mimeType: string; data: string } } | null {
  if (!item.imageUrl || !item.imageMimeType) return null;
  const filename = path.basename(item.imageUrl);
  const resolved = path.resolve(UPLOADS_DIR, filename);
  if (!resolved.startsWith(UPLOADS_DIR + path.sep)) return null;
  if (!fs.existsSync(resolved)) return null;
  const buffer = fs.readFileSync(resolved);
  return {
    inlineData: {
      mimeType: item.imageMimeType,
      data: buffer.toString('base64'),
    },
  };
}

export async function analyzeItemWithVisionAgent(
  item: Pick<ItemReport, 'itemName' | 'description' | 'category' | 'location'>,
  imageBuffer?: Buffer,
  imageMimeType?: string | null
): Promise<VisualIntelligence> {
  const ai = getAiClient();
  const parts: Array<{ text: string } | { inlineData: { mimeType: string; data: string } }> = [];

  if (imageBuffer && imageMimeType) {
    parts.push({
      inlineData: {
        mimeType: imageMimeType,
        data: imageBuffer.toString('base64'),
      },
    });
  }

  parts.push({
    text: `You are the FindIt AI Image Intelligence Agent for a university campus Lost & Found system.
Analyze the uploaded item photo (if provided) together with the campus report details below and extract structured visual identification attributes.
Item Name: ${item.itemName}
Category: ${item.category}
Campus Location: ${item.location}
Description: ${item.description}

Return concise, factual attributes only from what is visible in the photo or stated in the report.`,
  });

  const response = await ai.models.generateContent({
    model: GEMINI_MODEL,
    contents: { parts },
    config: {
      responseMimeType: 'application/json',
      responseSchema: {
        type: Type.OBJECT,
        properties: {
          primaryColor: { type: Type.STRING, description: 'Primary color or color palette of the item.' },
          brandOrModel: { type: Type.STRING, description: 'Brand, model, or "Unspecified" if unknown.' },
          distinctiveMarks: {
            type: Type.ARRAY,
            items: { type: Type.STRING },
            description: 'Up to 4 short distinctive visual traits (scratches, stickers, case style, accessories).',
          },
          material: { type: Type.STRING, description: 'Material or finish (e.g. matte aluminum, leather, nylon).' },
          visualSummary: { type: Type.STRING, description: 'One concise factual sentence summarizing the item for matching.' },
        },
        required: ['primaryColor', 'brandOrModel', 'distinctiveMarks', 'material', 'visualSummary'],
      },
    },
  });

  const parsed = JSON.parse((response.text ?? '{}').trim()) as Omit<VisualIntelligence, 'analyzedAt'>;
  return {
    primaryColor: parsed.primaryColor || 'Unspecified',
    brandOrModel: parsed.brandOrModel || 'Unspecified',
    distinctiveMarks: Array.isArray(parsed.distinctiveMarks) ? parsed.distinctiveMarks.slice(0, 4) : [],
    material: parsed.material || 'Unspecified',
    visualSummary: parsed.visualSummary || item.description,
    analyzedAt: new Date().toISOString(),
  };
}

export interface CandidateMatchEvaluation {
  candidateId: string;
  matchPercentage: number;
  visualScore: number;
  contextScore: number;
  matchedAttributes: string[];
  agentReasoning: string;
}

export async function runMultiAgentMatching(
  sourceItem: ItemReport,
  candidates: ItemReport[]
): Promise<CandidateMatchEvaluation[]> {
  if (candidates.length === 0) return [];
  const ai = getAiClient();

  const parts: Array<{ text: string } | { inlineData: { mimeType: string; data: string } }> = [];
  const sourceImage = loadItemImageInlinePart(sourceItem);
  if (sourceImage) {
    parts.push({ text: `Reference ${sourceItem.type.toUpperCase()} item image (${sourceItem.reportCode}):` });
    parts.push(sourceImage);
  }

  const candidateSummaries = candidates.slice(0, 12).map((c) => ({
    candidateId: c.id,
    reportCode: c.reportCode,
    type: c.type,
    itemName: c.itemName,
    category: c.category,
    description: c.description,
    location: c.location,
    date: c.date,
    time: c.time,
    visualIntelligence: c.visualIntelligence,
  }));

  for (const candidate of candidates.slice(0, 4)) {
    const imgPart = loadItemImageInlinePart(candidate);
    if (imgPart) {
      parts.push({ text: `Candidate ${candidate.type.toUpperCase()} image (${candidate.id} / ${candidate.reportCode}):` });
      parts.push(imgPart);
    }
  }

  parts.push({
    text: `You are the FindIt AI Multi-Agent Matching Coordinator (combining Vision Agent + Campus Context Agent).
Compare the reference ${sourceItem.type.toUpperCase()} report against each candidate ${sourceItem.type === 'lost' ? 'FOUND' : 'LOST'} report.

Reference Report:
${JSON.stringify({
  id: sourceItem.id,
  reportCode: sourceItem.reportCode,
  type: sourceItem.type,
  itemName: sourceItem.itemName,
  category: sourceItem.category,
  description: sourceItem.description,
  location: sourceItem.location,
  date: sourceItem.date,
  time: sourceItem.time,
  visualIntelligence: sourceItem.visualIntelligence,
})}

Candidate Reports:
${JSON.stringify(candidateSummaries)}

Score each candidate realistically from 0 to 100:
- visualScore (0-100): alignment of object type, color, brand, material, and visual traits.
- contextScore (0-100): campus location proximity, category alignment, and date/time plausibility.
- matchPercentage (0-100): weighted overall confidence.
Only include candidates with matchPercentage >= 35. Provide concise, specific reasoning and up to 4 matchedAttributes.`,
  });

  const response = await ai.models.generateContent({
    model: GEMINI_MODEL,
    contents: { parts },
    config: {
      responseMimeType: 'application/json',
      responseSchema: {
        type: Type.ARRAY,
        items: {
          type: Type.OBJECT,
          properties: {
            candidateId: { type: Type.STRING },
            matchPercentage: { type: Type.INTEGER },
            visualScore: { type: Type.INTEGER },
            contextScore: { type: Type.INTEGER },
            matchedAttributes: { type: Type.ARRAY, items: { type: Type.STRING } },
            agentReasoning: { type: Type.STRING },
          },
          required: ['candidateId', 'matchPercentage', 'visualScore', 'contextScore', 'matchedAttributes', 'agentReasoning'],
        },
      },
    },
  });

  const results = JSON.parse((response.text ?? '[]').trim()) as CandidateMatchEvaluation[];
  const validIds = new Set(candidates.map((c) => c.id));
  return results
    .filter((r) => validIds.has(r.candidateId) && r.matchPercentage >= 35)
    .map((r) => ({
      candidateId: r.candidateId,
      matchPercentage: Math.max(0, Math.min(100, Math.round(r.matchPercentage))),
      visualScore: Math.max(0, Math.min(100, Math.round(r.visualScore))),
      contextScore: Math.max(0, Math.min(100, Math.round(r.contextScore))),
      matchedAttributes: Array.isArray(r.matchedAttributes) ? r.matchedAttributes.slice(0, 4) : [],
      agentReasoning: r.agentReasoning || 'Visual and campus context alignment detected.',
    }));
}

export async function generateVerificationQuestions(
  lostItem: ItemReport,
  foundItem: ItemReport
): Promise<string[]> {
  const ai = getAiClient();

  const prompt = `You are the FindIt AI Ownership Verification Agent for campus security.
Generate exactly 3 clear, specific ownership verification questions to confirm that the student claiming this found item is its legitimate owner.
Do NOT reveal the hiddenDetail verbatim in the question; instead, ask about that attribute indirectly (for example, ask about stickers, contents, engraving, lock screen, or specific wear marks).

Lost Item Report:
- Name: ${lostItem.itemName}
- Category: ${lostItem.category}
- Location: ${lostItem.location}
- Date/Time: ${lostItem.date} ${lostItem.time}
- Description: ${lostItem.description}

Found Item Report:
- Name: ${foundItem.itemName}
- Category: ${foundItem.category}
- Location: ${foundItem.location}
- Date/Time: ${foundItem.date} ${foundItem.time}
- Description: ${foundItem.description}
- Visual Attributes: ${JSON.stringify(foundItem.visualIntelligence)}
- Finder Hidden Note (DO NOT REVEAL): ${foundItem.hiddenDetail || 'None provided'}

Return exactly 3 concise verification questions.`;

  const response = await ai.models.generateContent({
    model: GEMINI_MODEL,
    contents: prompt,
    config: {
      responseMimeType: 'application/json',
      responseSchema: {
        type: Type.OBJECT,
        properties: {
          questions: {
            type: Type.ARRAY,
            items: { type: Type.STRING },
            description: 'Exactly 3 ownership verification questions.',
          },
        },
        required: ['questions'],
      },
    },
  });

  const parsed = JSON.parse((response.text ?? '{}').trim()) as { questions?: string[] };
  if (!Array.isArray(parsed.questions) || parsed.questions.length === 0) {
    throw new Error('Verification Agent did not return verification questions.');
  }
  return parsed.questions.slice(0, 3);
}

export async function evaluateOwnershipClaim(
  lostItem: ItemReport,
  foundItem: ItemReport,
  questionsAndAnswers: VerificationQA[]
): Promise<{ confidence: number; assessment: string }> {
  const ai = getAiClient();

  const prompt = `You are the FindIt AI Ownership Verification Evaluator assisting a university Lost & Found administrator.
Evaluate the claimant's answers against the found item's actual report details, visual analysis, and finder's confidential note.

Found Item Details:
- Name: ${foundItem.itemName}
- Category: ${foundItem.category}
- Description: ${foundItem.description}
- Location & Time: ${foundItem.location} on ${foundItem.date} at ${foundItem.time}
- Visual Analysis: ${JSON.stringify(foundItem.visualIntelligence)}
- Finder Confidential Detail: ${foundItem.hiddenDetail || 'None provided'}

Lost Item Report by Claimant:
- Name: ${lostItem.itemName}
- Description: ${lostItem.description}
- Claimant Hidden Detail: ${lostItem.hiddenDetail || 'None provided'}

Claimant Verification Q&A:
${questionsAndAnswers.map((qa, idx) => `Q${idx + 1}: ${qa.question}\nA${idx + 1}: ${qa.answer}`).join('\n\n')}

Return:
- confidence: integer 0-100 reflecting how well the answers verify genuine ownership.
- assessment: 2 concise, objective sentences for the campus admin summarizing matches or discrepancies.`;

  const response = await ai.models.generateContent({
    model: GEMINI_MODEL,
    contents: prompt,
    config: {
      responseMimeType: 'application/json',
      responseSchema: {
        type: Type.OBJECT,
        properties: {
          confidence: { type: Type.INTEGER },
          assessment: { type: Type.STRING },
        },
        required: ['confidence', 'assessment'],
      },
    },
  });

  const parsed = JSON.parse((response.text ?? '{}').trim()) as { confidence?: number; assessment?: string };
  return {
    confidence: Math.max(0, Math.min(100, Math.round(parsed.confidence ?? 50))),
    assessment: parsed.assessment || 'Claimant submitted verification responses for administrative review.',
  };
}
