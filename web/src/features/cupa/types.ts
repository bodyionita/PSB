// Wire types of /api/v1/cupa-faraonului (server: app/cupa/models.py). Decimals travel as strings.
export type Phase = 'LOBBY' | 'COUNTDOWN' | 'OPEN' | 'RESULTS' | 'FINISHED';
export type Action = 'join' | 'leave' | 'start' | 'answer' | 'next' | 'release' | 'newGame' | 'reset';

export interface Status {
  enabled: boolean;
  session: 'none' | 'entered' | 'seated';
  name: string | null;
}

export interface Seat {
  seat: number;
  name: string;
  state: 'free' | 'taken' | 'mine';
  isHost: boolean;
  connected: boolean;
  inLot: boolean;
}

export interface Standing {
  place: number;
  seat: number;
  name: string;
  points: number;
  exact: number;
}

export interface Result {
  correct: string;
  maxPoints: number;
  fact: string;
  sourceTitle: string;
  sourceUrl: string;
  referenceDate: string;
  rows: {
    seat: number;
    name: string;
    value: string | null;
    errorLabel: string | null;
    points: number;
  }[];
  standings: Standing[];
  roundStandings: Standing[] | null;
}

export interface QuestionSet {
  id: string;
  name: string;
  questions: number;
  demo: boolean;
  played: boolean;
}

export interface Question {
  prompt: string;
  hint: string | null;
  unit: string;
}

export interface Snapshot {
  gameId: string;
  gameNumber: number;
  seq: number;
  revision: number;
  phase: Phase;
  demo: boolean;
  /** For the host, in the lobby. */
  sets: QuestionSet[];
  serverNow: number;
  opensAt: number | null;
  closesAt: number | null;
  round: { number: number; total: number; title: string } | null;
  questionIndex: number;
  total: number;
  lotSize: number;
  answeredCount: number;
  roster: Seat[];
  me: { seat: number; name: string; isHost: boolean; inLot: boolean } | null;
  question: Question | null;
  ownSubmission: string | null;
  result: Result | null;
  allowedActions: Action[];
}

/** What the host's screen showed when they confirmed; the server works out the target itself. */
export interface HostCommand {
  expectedGameId: string;
  expectedPhase: Phase;
  expectedQuestionIndex: number;
  expectedRevision: number;
  idempotencyKey: string;
}
